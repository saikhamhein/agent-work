mod common;
use common::*;
use serde_json::json;
use std::sync::Arc;
use tokio::sync::Barrier;

#[tokio::test]
async fn authentication_session_identity_and_server_owned_fields() {
    let f = Fixture::new().await;
    for actor in [None, Some("invalid-test-secret")] {
        error(
            request(&f.app, actor, "GET", "/v1/health", None, None).await,
            401,
            "unauthorized",
        );
    }
    assert_eq!(
        f.get("/v1/health").await,
        json!({"status":"ok","api_version":1})
    );
    error(
        post(
            &f.app,
            UNREGISTERED,
            "/v1/projects",
            json!({"name":"spoof"}),
        )
        .await,
        403,
        "forbidden",
    );
    let me = ok(
        request(&f.app, Some(ALICE), "GET", "/v1/sessions/me", None, None).await,
        200,
    );
    assert_eq!(id(&me), ALICE);
    error(
        post(
            &f.app,
            ALICE,
            "/v1/sessions",
            json!({"provider":"codex","machine":ALICE,"session_id":BOB}),
        )
        .await,
        400,
        "invalid_request",
    );
    let mismatch = post(
        &f.app,
        ALICE,
        "/v1/sessions",
        json!({"provider":"claude","machine":ALICE,"native_chat_id":null}),
    )
    .await;
    assert_eq!(mismatch.0, 409, "immutable metadata: {}", mismatch.1);
    assert_eq!(
        ok(
            request(&f.app, Some(ALICE), "GET", "/v1/sessions/me", None, None).await,
            200
        ),
        me
    );
    error(
        post(
            &f.app,
            ALICE,
            "/v1/projects",
            json!({"name":"worker project"}),
        )
        .await,
        403,
        "forbidden",
    );
    error(
        post(
            &f.app,
            COORD,
            "/v1/projects",
            json!({"name":"spoof","coordinator_session_id":ALICE}),
        )
        .await,
        400,
        "invalid_request",
    );
}

#[tokio::test]
async fn approval_is_explicit_designated_and_proposed_work_cannot_run() {
    let f = Fixture::new().await;
    let plan = f.propose(vec![task("a", vec![], vec![])]).await;
    let tasks = f.tasks_for(&plan).await;
    assert_eq!(tasks[0]["stage"], "proposed");
    let ready = f
        .get(&format!("/v1/projects/{}/ready", f.project_id()))
        .await;
    assert_eq!(ready["items"], json!([]));
    let result = f
        .act(
            ALICE,
            &tasks[0],
            "claim",
            json!({"workspace":workspace(ALICE,"proposed")}),
        )
        .await;
    assert_eq!(result.0, 409, "proposed claim must fail: {}", result.1);
    for actor in [ALICE, OTHER_COORD] {
        error(
            post(
                &f.app,
                actor,
                &format!("/v1/plans/{}/approve", id(&plan)),
                json!({"expected_revision":revision(&plan),"message_ref":"test:approval"}),
            )
            .await,
            403,
            "forbidden",
        );
    }
    error(
        post(
            &f.app,
            COORD,
            &format!("/v1/plans/{}/approve", id(&plan)),
            json!({"expected_revision":revision(&plan),"message_ref":" "}),
        )
        .await,
        400,
        "invalid_request",
    );
    let approved = f.approve(&plan).await;
    assert_eq!(approved["approval"]["session_id"], COORD);
    assert_eq!(revision(&approved), revision(&plan) + 1);
    assert_eq!(f.tasks_for(&approved).await[0]["stage"], "ready");
    let mut subdivision = task("ignored", vec![], vec![]);
    subdivision.as_object_mut().unwrap().remove("key");
    subdivision["scope_basis"] = json!("Within approved acceptance");
    subdivision["expected_revision"] = json!(revision(&approved));
    for actor in [ALICE, OTHER_COORD] {
        error(
            post(
                &f.app,
                actor,
                &format!("/v1/plans/{}/tasks", id(&plan)),
                subdivision.clone(),
            )
            .await,
            403,
            "forbidden",
        );
    }
    assert_eq!(f.tasks_for(&approved).await.len(), 1);
    let child = ok(
        post(
            &f.app,
            COORD,
            &format!("/v1/plans/{}/tasks", id(&plan)),
            subdivision,
        )
        .await,
        201,
    );
    assert_eq!(child["stage"], "ready");
    assert_eq!(child["plan_id"], plan["id"]);
}

#[tokio::test]
async fn plan_creation_is_atomic_for_cycles_unknown_keys_and_bad_resources() {
    let f = Fixture::new().await;
    let cases = [
        (
            vec![task("a", vec![], vec!["b"]), task("b", vec![], vec!["a"])],
            "dependency_cycle",
        ),
        (vec![task("a", vec![], vec!["absent"])], "invalid_request"),
        (
            vec![task("same", vec![], vec![]), task("same", vec![], vec![])],
            "invalid_request",
        ),
        (
            vec![task(
                "a",
                vec![path("src", "directory"), path("src/a.rs", "file")],
                vec![],
            )],
            "invalid_request",
        ),
    ];
    let before = f.events().await;
    for (tasks, code) in cases {
        let status = if code == "dependency_cycle" { 409 } else { 400 };
        error(post(&f.app,ALICE,&format!("/v1/projects/{}/plans",f.project_id()),json!({"title":"Invalid plan","scope":"scope","acceptance_criteria":["required"],"tasks":tasks})).await,status,code);
        assert_eq!(
            f.get(&format!("/v1/projects/{}/plans", f.project_id()))
                .await["items"],
            json!([])
        );
        assert_eq!(
            f.get(&format!("/v1/projects/{}/tasks", f.project_id()))
                .await["items"],
            json!([])
        );
        assert_eq!(
            f.events().await,
            before,
            "failed plan must not leave events"
        );
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn simultaneous_claims_have_exactly_one_owner_and_one_claim_event() {
    let f = Fixture::new().await;
    let t = f
        .approved(vec![task("race", vec![path("src", "directory")], vec![])])
        .await
        .remove(0);
    let barrier = Arc::new(Barrier::new(8));
    let mut handles = vec![];
    for index in 0..8 {
        let actor = if index % 2 == 0 { ALICE } else { BOB };
        let app = f.app.clone();
        let barrier = barrier.clone();
        let task = t.clone();
        handles.push(tokio::spawn(async move {
            barrier.wait().await;
            post(&app,actor,&format!("/v1/tasks/{}/claim",id(&task)),json!({"expected_revision":revision(&task),"workspace":workspace(actor,&format!("race-{index}"))})).await
        }));
    }
    let mut winners = vec![];
    for handle in handles {
        let result = handle.await.unwrap();
        if result.0 == 200 {
            winners.push(result.1)
        } else {
            assert_eq!(result.0, 409, "losing claim {}", result.1);
        }
    }
    assert_eq!(winners.len(), 1);
    assert_eq!(f.task(&t).await, winners[0]);
    let events = f.events().await;
    let claims = events["items"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|e| e["task_id"] == t["id"] && e["kind"] == "task.claimed")
        .count();
    assert_eq!(claims, 1);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn overlapping_reservation_failure_is_atomic_and_disjoint_work_is_concurrent() {
    let f = Fixture::new().await;
    let ts = f
        .approved(vec![
            task("held", vec![path("src", "directory")], vec![]),
            task(
                "overlap",
                vec![named("qa:free-first"), path("src/a.rs", "file")],
                vec![],
            ),
            task(
                "independent",
                vec![named("qa:free-first"), path("src2/a.rs", "file")],
                vec![],
            ),
            task("another", vec![path("docs/a.md", "file")], vec![]),
        ])
        .await;
    let held = f.claim(ALICE, &ts[0]).await;
    let conflict = error(
        f.act(
            BOB,
            &ts[1],
            "claim",
            json!({"workspace":workspace(BOB,"overlap")}),
        )
        .await,
        409,
        "resource_conflict",
    );
    assert_eq!(conflict["error"]["details"]["task_id"], held["id"]);
    assert_eq!(conflict["error"]["details"]["owner_session_id"], ALICE);
    assert!(conflict["error"]["details"]["resource"].is_object());
    assert_eq!(
        f.task(&ts[1]).await,
        ts[1],
        "failed multi-resource claim changed task"
    );
    let (one, two) = tokio::join!(f.claim(BOB, &ts[2]), f.claim(REVIEWER, &ts[3]));
    assert_eq!(one["stage"], "working");
    assert_eq!(two["stage"], "working");
}

#[tokio::test]
async fn resources_normalize_component_boundaries_and_reject_traversal() {
    let f = Fixture::new().await;
    for bad in [
        "../secret",
        "src/../secret",
        "/absolute",
        "C:\\absolute",
        "C:relative",
        "\\\\server\\share",
        "src\0file",
        "",
    ] {
        let tasks = vec![task("bad", vec![path(bad, "file")], vec![])];
        error(post(&f.app,ALICE,&format!("/v1/projects/{}/plans",f.project_id()),json!({"title":"bad","scope":"scope","acceptance_criteria":["reject"],"tasks":tasks})).await,400,"invalid_request");
    }
    let ts = f
        .approved(vec![
            task(
                "normalized",
                vec![path("src\\./nested//", "directory")],
                vec![],
            ),
            task("child", vec![path("src/nested/a.rs", "file")], vec![]),
            task("sibling", vec![path("src/nested2/a.rs", "file")], vec![]),
            task("case", vec![path("Src/nested/a.rs", "file")], vec![]),
        ])
        .await;
    f.claim(ALICE, &ts[0]).await;
    error(
        f.act(
            BOB,
            &ts[1],
            "claim",
            json!({"workspace":workspace(BOB,"child")}),
        )
        .await,
        409,
        "resource_conflict",
    );
    f.claim(BOB, &ts[2]).await;
    f.claim(REVIEWER, &ts[3]).await;
}

#[tokio::test]
async fn whole_repo_and_file_ancestor_declarations_conflict() {
    for (held, other) in [
        (path(".", "directory"), path("anything/file", "file")),
        (path("src", "file"), path("src/a.rs", "file")),
        (path("src/a.rs", "file"), path("src", "file")),
    ] {
        let f = Fixture::new().await;
        let ts = f
            .approved(vec![
                task("held", vec![held], vec![]),
                task("other", vec![other], vec![]),
            ])
            .await;
        f.claim(ALICE, &ts[0]).await;
        error(
            f.act(
                BOB,
                &ts[1],
                "claim",
                json!({"workspace":workspace(BOB,"other")}),
            )
            .await,
            409,
            "resource_conflict",
        );
    }
}

#[tokio::test]
async fn paths_are_project_scoped_but_names_are_global_and_exact() {
    let f = Fixture::new().await;
    let first = f
        .approved(vec![task(
            "held",
            vec![path("src", "directory"), named("hardware:qa-board")],
            vec![],
        )])
        .await;
    f.claim(ALICE, &first[0]).await;
    let second = ok(
        post(
            &f.app,
            OTHER_COORD,
            "/v1/projects",
            json!({"name":"Other project"}),
        )
        .await,
        201,
    );
    let plan = f
        .propose_in(
            id(&second),
            vec![
                task("path", vec![path("src/a.rs", "file")], vec![]),
                task("same-name", vec![named("hardware:qa-board")], vec![]),
                task("namespace", vec![named("deployment:qa-board")], vec![]),
                task("case", vec![named("hardware:QA-board")], vec![]),
            ],
        )
        .await;
    let plan=ok(post(&f.app,OTHER_COORD,&format!("/v1/plans/{}/approve",id(&plan)),json!({"expected_revision":revision(&plan),"message_ref":"test:second-project-approval"})).await,200);
    let ts = f.tasks_for(&plan).await;
    f.claim(BOB, &ts[0]).await;
    error(
        f.act(
            BOB,
            &ts[1],
            "claim",
            json!({"workspace":workspace(BOB,"global-name")}),
        )
        .await,
        409,
        "resource_conflict",
    );
    f.claim(BOB, &ts[2]).await;
    f.claim(REVIEWER, &ts[3]).await;
}

#[tokio::test]
async fn dependencies_block_execution_until_done_and_cycles_roll_back() {
    let f = Fixture::new().await;
    let ts = f
        .approved(vec![
            task("first", vec![], vec![]),
            task("dependent", vec![], vec!["first"]),
        ])
        .await;
    let ready = f
        .get(&format!("/v1/projects/{}/ready", f.project_id()))
        .await;
    assert_eq!(
        ready["items"]
            .as_array()
            .unwrap()
            .iter()
            .map(|t| id(t))
            .collect::<Vec<_>>(),
        vec![id(&ts[0])]
    );
    error(
        f.act(
            BOB,
            &ts[1],
            "claim",
            json!({"workspace":workspace(BOB,"dependent")}),
        )
        .await,
        409,
        "dependency_unmet",
    );
    error(
        f.act(
            COORD,
            &ts[0],
            "dependencies",
            json!({"dependencies":[id(&ts[1])],"reason":"cycle attempt"}),
        )
        .await,
        409,
        "dependency_cycle",
    );
    assert_eq!(f.task(&ts[0]).await, ts[0]);
    let reviewed = f.reviewed(&ts[0]).await;
    let integrating = f.integrate(&reviewed).await;
    error(
        f.act(
            BOB,
            &ts[1],
            "claim",
            json!({"workspace":workspace(BOB,"still-dependent")}),
        )
        .await,
        409,
        "dependency_unmet",
    );
    f.complete(&integrating).await;
    f.claim(BOB, &ts[1]).await;
}

#[tokio::test]
async fn revisions_and_persisted_idempotency_bind_identity_path_and_body() {
    let mut f = Fixture::new().await;
    let t = f
        .approved(vec![task("retry", vec![], vec![])])
        .await
        .remove(0);
    let route = format!("/v1/tasks/{}/claim", id(&t));
    let body = json!({"expected_revision":revision(&t),"workspace":workspace(ALICE,"retry")});
    let key = "qa-stable-retry-key";
    let original = request(
        &f.app,
        Some(ALICE),
        "POST",
        &route,
        Some(body.clone()),
        Some(key),
    )
    .await;
    assert_eq!(original.0, 200, "{}", original.1);
    let before = f.events().await;
    f.restart();
    assert_eq!(
        request(
            &f.app,
            Some(ALICE),
            "POST",
            &route,
            Some(body.clone()),
            Some(key)
        )
        .await,
        original
    );
    assert_eq!(f.events().await, before, "retry appended event");
    let mut changed = body.clone();
    changed["workspace"]["branch"] = json!("different");
    error(
        request(
            &f.app,
            Some(ALICE),
            "POST",
            &route,
            Some(changed),
            Some(key),
        )
        .await,
        409,
        "idempotency_conflict",
    );
    error(
        request(
            &f.app,
            Some(ALICE),
            "POST",
            &format!("/v1/tasks/{}/renew", id(&t)),
            Some(body.clone()),
            Some(key),
        )
        .await,
        409,
        "idempotency_conflict",
    );
    let other = request(&f.app, Some(BOB), "POST", &route, Some(body), Some(key)).await;
    assert_eq!(
        other.0, 409,
        "other identity must not receive stored success: {}",
        other.1
    );
    assert_ne!(other.1, original.1);
    error(f.act(ALICE,&t,"handoff",json!({"lease_id":lease(&original.1),"summary":"stale","next_steps":[],"decisions":[],"evidence":[]})).await,409,"revision_conflict");
    assert_eq!(f.task(&t).await, original.1);
}

#[tokio::test]
async fn mutation_keys_revisions_and_failed_retry_have_explicit_contracts() {
    let f = Fixture::new().await;
    let t = f.approved(vec![task("a", vec![], vec![])]).await.remove(0);
    let route = format!("/v1/tasks/{}/claim", id(&t));
    let body = json!({"expected_revision":revision(&t),"workspace":workspace(ALICE,"a")});
    error(
        request(
            &f.app,
            Some(ALICE),
            "POST",
            &route,
            Some(body.clone()),
            None,
        )
        .await,
        400,
        "invalid_request",
    );
    error(
        post(
            &f.app,
            ALICE,
            &route,
            json!({"workspace":workspace(ALICE,"a")}),
        )
        .await,
        400,
        "invalid_request",
    );
    let mut bad = body.clone();
    bad["workspace"]["current_commit"] = json!("short-oid");
    error(
        request(
            &f.app,
            Some(ALICE),
            "POST",
            &route,
            Some(bad),
            Some("qa-failed-key"),
        )
        .await,
        400,
        "invalid_request",
    );
    ok(
        request(
            &f.app,
            Some(ALICE),
            "POST",
            &route,
            Some(body),
            Some("qa-failed-key"),
        )
        .await,
        200,
    );
}

#[tokio::test]
async fn expiry_retains_holds_once_and_transfer_fences_the_old_owner() {
    let mut f = Fixture::new().await;
    let ts = f
        .approved(vec![
            task("held", vec![path("src", "directory")], vec![]),
            task("competitor", vec![path("src/a.rs", "file")], vec![]),
        ])
        .await;
    let working = f.claim(ALICE, &ts[0]).await;
    let working=ok(f.act(ALICE,&working,"handoff",json!({"lease_id":lease(&working),"summary":"Recover this workspace","decisions":["Keep parser"],"next_steps":["Inspect diff"],"evidence":["test:handoff"]})).await,200);
    f.expire(&working);
    f.restart();
    let expired = f.task(&working).await;
    assert_eq!(expired["stage"], "working");
    assert_eq!(expired["recovery_required"], true);
    assert_eq!(expired["owner_session_id"], ALICE);
    assert_eq!(expired["handoff"], working["handoff"]);
    assert_eq!(expired["lease"]["id"], working["lease"]["id"]);
    assert_eq!(revision(&expired), revision(&working) + 1);
    let events = f.events().await;
    assert_eq!(f.task(&working).await, expired);
    assert_eq!(f.events().await, events, "expiry emitted twice");
    let renew = f
        .act(
            ALICE,
            &expired,
            "renew",
            json!({"lease_id":lease(&expired)}),
        )
        .await;
    assert_eq!(renew.0, 409, "expired owner renewed: {}", renew.1);
    error(
        f.act(
            BOB,
            &ts[1],
            "claim",
            json!({"workspace":workspace(BOB,"competitor")}),
        )
        .await,
        409,
        "resource_conflict",
    );
    let transfer = json!({"action":"transfer","reason":"Session interrupted","inspection_evidence":["test:inspected workspace and handoff"],"target_session_id":BOB,"workspace":workspace(BOB,"transfer")});
    for actor in [ALICE, OTHER_COORD] {
        error(
            f.act(actor, &expired, "recover", transfer.clone()).await,
            403,
            "forbidden",
        );
    }
    let transferred = ok(f.act(COORD, &expired, "recover", transfer).await, 200);
    assert_eq!(transferred["owner_session_id"], BOB);
    assert_eq!(transferred["recovery_required"], false);
    assert_ne!(lease(&transferred), lease(&expired));
    let stale=f.act(ALICE,&transferred,"handoff",json!({"lease_id":lease(&expired),"summary":"stale old owner","decisions":[],"next_steps":[],"evidence":[]})).await;
    assert!(
        matches!(stale.0, 403 | 409),
        "superseded owner accepted: {}",
        stale.1
    );
    assert_eq!(f.task(&transferred).await, transferred);
    ok(
        f.act(
            BOB,
            &transferred,
            "renew",
            json!({"lease_id":lease(&transferred)}),
        )
        .await,
        200,
    );
}

#[tokio::test]
async fn expired_claim_replay_is_safe_but_does_not_restore_live_authority() {
    let f = Fixture::new().await;
    let t = f
        .approved(vec![task("retry-expired", vec![], vec![])])
        .await
        .remove(0);
    let route = format!("/v1/tasks/{}/claim", id(&t));
    let body =
        json!({"expected_revision":revision(&t),"workspace":workspace(ALICE,"retry-expired")});
    let first = request(
        &f.app,
        Some(ALICE),
        "POST",
        &route,
        Some(body.clone()),
        Some("qa-expiring-claim"),
    )
    .await;
    assert_eq!(first.0, 200, "{}", first.1);
    f.expire(&first.1);
    assert_eq!(
        request(
            &f.app,
            Some(ALICE),
            "POST",
            &route,
            Some(body),
            Some("qa-expiring-claim")
        )
        .await,
        first
    );
    let current = f.task(&t).await;
    assert_eq!(current["recovery_required"], true);
    assert_eq!(
        f.act(
            ALICE,
            &current,
            "renew",
            json!({"lease_id":lease(&first.1)})
        )
        .await
        .0,
        409
    );
}

#[tokio::test]
async fn approval_is_commit_bound_independent_and_invalidated_by_rework() {
    let f = Fixture::new().await;
    let t = f
        .approved(vec![task("review", vec![path("src", "directory")], vec![])])
        .await
        .remove(0);
    let working = f.claim(ALICE, &t).await;
    error(
        f.act(
            ALICE,
            &working,
            "submit",
            json!({"lease_id":lease(&working),"commit":B,"evidence":["test:wrong-commit"]}),
        )
        .await,
        409,
        "invalid_state",
    );
    let submitted = f.submit(&working).await;
    error(
        f.act(ALICE, &submitted, "review/claim", json!({"commit":A}))
            .await,
        403,
        "forbidden",
    );
    let reviewing = ok(
        f.act(BOB, &submitted, "review/claim", json!({"commit":A}))
            .await,
        200,
    );
    error(f.act(BOB,&reviewing,"review/decide",json!({"lease_id":lease(&reviewing),"commit":B,"decision":"approved","summary":"Wrong commit","evidence":["test:review"]})).await,409,"invalid_state");
    let reviewed=ok(f.act(BOB,&reviewing,"review/decide",json!({"lease_id":lease(&reviewing),"commit":A,"decision":"approved","summary":"Same provider, independent session","evidence":["test:review"]})).await,200);
    assert_eq!(reviewed["review"]["reviewer_session_id"], BOB);
    let rework=ok(f.act(COORD,&reviewed,"recover",json!({"action":"rework","reason":"New implementation needed","inspection_evidence":["test:inspected reviewed diff"],"target_session_id":ALICE,"workspace":workspace(ALICE,"rework")})).await,200);
    assert!(rework["review"].is_null());
    assert!(rework["submission"].is_null());
    let rework=ok(f.act(ALICE,&rework,"checkpoint",json!({"lease_id":lease(&rework),"summary":"Changed implementation","decisions":[],"next_steps":["Review new commit"],"evidence":["test:new-check"],"current_commit":B})).await,200);
    let submitted = ok(
        f.act(
            ALICE,
            &rework,
            "submit",
            json!({"lease_id":lease(&rework),"commit":B,"evidence":["test:new-validation"]}),
        )
        .await,
        200,
    );
    let attempt=f.act(COORD,&submitted,"integrate",json!({"commit":B,"validation_evidence":["test:new-validation"],"authorization_ref":"test:approval"})).await;
    assert_eq!(
        attempt.0, 409,
        "old approval integrated changed commit: {}",
        attempt.1
    );
    assert!(f.task(&submitted).await["review"].is_null());
}

#[tokio::test]
async fn review_changes_release_resources_but_do_not_complete_or_unblock_dependents() {
    let f = Fixture::new().await;
    let ts = f
        .approved(vec![
            task("a", vec![named("qa:review-board")], vec![]),
            task("other", vec![named("qa:review-board")], vec![]),
            task("dependent", vec![], vec!["a"]),
        ])
        .await;
    let working = f.claim(ALICE, &ts[0]).await;
    let submitted = f.submit(&working).await;
    error(
        f.act(
            BOB,
            &ts[1],
            "claim",
            json!({"workspace":workspace(BOB,"held-in-review")}),
        )
        .await,
        409,
        "resource_conflict",
    );
    let reviewing = ok(
        f.act(REVIEWER, &submitted, "review/claim", json!({"commit":A}))
            .await,
        200,
    );
    let changes=ok(f.act(REVIEWER,&reviewing,"review/decide",json!({"lease_id":lease(&reviewing),"commit":A,"decision":"changes_requested","summary":"Add missing case","evidence":["test:review-failure"]})).await,200);
    assert_eq!(changes["stage"], "ready");
    assert!(changes["owner_session_id"].is_null());
    assert_eq!(changes["review"]["decision"], "changes_requested");
    f.claim(BOB, &ts[1]).await;
    error(
        f.act(
            ALICE,
            &ts[2],
            "claim",
            json!({"workspace":workspace(ALICE,"still-blocked")}),
        )
        .await,
        409,
        "dependency_unmet",
    );
}

#[tokio::test]
async fn coordinator_authority_evidence_and_project_integration_slot_are_enforced() {
    let f = Fixture::new().await;
    let ts = f
        .approved(vec![
            task("one", vec![], vec![]),
            task("two", vec![], vec![]),
        ])
        .await;
    let one = f.reviewed(&ts[0]).await;
    let two = f.reviewed(&ts[1]).await;
    let body = json!({"commit":A,"validation_evidence":["test:validation"],"authorization_ref":"test:user-approval"});
    for actor in [ALICE, OTHER_COORD] {
        error(
            f.act(actor, &one, "integrate", body.clone()).await,
            403,
            "forbidden",
        );
    }
    for invalid in [
        json!({"commit":A,"validation_evidence":[],"authorization_ref":"test:user-approval"}),
        json!({"commit":A,"validation_evidence":["test:validation"],"authorization_ref":" "}),
    ] {
        error(
            f.act(COORD, &one, "integrate", invalid).await,
            400,
            "invalid_request",
        );
    }
    let one = f.integrate(&one).await;
    let conflict = error(
        f.act(COORD, &two, "integrate", body.clone()).await,
        409,
        "integration_busy",
    );
    assert_eq!(conflict["error"]["details"]["task_id"], one["id"]);
    assert!(
        conflict["error"]["details"]["session_id"] == COORD
            || conflict["error"]["details"]["owner_session_id"] == COORD,
        "conflict must identify occupying session: {conflict}"
    );
    let completion = json!({"lease_id":lease(&one),"reviewed_commit":A,"resulting_commit":B,"evidence":["test:acceptance"]});
    for actor in [ALICE, OTHER_COORD] {
        error(
            f.act(actor, &one, "complete", completion.clone()).await,
            403,
            "forbidden",
        );
    }
    error(
        f.act(
            COORD,
            &one,
            "complete",
            json!({"lease_id":lease(&one),"reviewed_commit":A,"resulting_commit":B,"evidence":[]}),
        )
        .await,
        400,
        "invalid_request",
    );
    error(f.act(COORD,&one,"complete",json!({"lease_id":lease(&one),"reviewed_commit":C,"resulting_commit":B,"evidence":["test:wrong-reviewed"]})).await,409,"invalid_state");
    let done = f.complete(&one).await;
    assert_eq!(done["stage"], "done");
    assert_eq!(done["completion"]["commit"], B);
    f.integrate(&two).await;
    let terminal = f
        .act(
            COORD,
            &done,
            "cancel",
            json!({"reason":"terminal mutation","inspection_evidence":["test:inspection"]}),
        )
        .await;
    assert_eq!(terminal.0, 409, "terminal task changed: {}", terminal.1);
    ok(
        f.act(
            ALICE,
            &done,
            "comment",
            json!({"message":"Acceptance follow-up","reply_to_event_id":null}),
        )
        .await,
        200,
    );
}

#[tokio::test]
async fn expired_integration_slot_survives_restart_until_explicit_recovery() {
    let mut f = Fixture::new().await;
    let ts = f
        .approved(vec![
            task("one", vec![], vec![]),
            task("two", vec![], vec![]),
        ])
        .await;
    let one = f.reviewed(&ts[0]).await;
    let two = f.reviewed(&ts[1]).await;
    let one = f.integrate(&one).await;
    f.expire(&one);
    f.restart();
    let expired = f.task(&one).await;
    assert_eq!(expired["stage"], "integrating");
    assert_eq!(expired["recovery_required"], true);
    let status = f
        .get(&format!("/v1/projects/{}/status", f.project_id()))
        .await;
    assert_eq!(status["integration"]["task_id"], one["id"]);
    assert_eq!(status["integration"]["recovery_required"], true);
    error(f.act(COORD,&two,"integrate",json!({"commit":A,"validation_evidence":["test:validation"],"authorization_ref":"test:approval"})).await,409,"integration_busy");
    let resumed=ok(f.act(COORD,&expired,"recover",json!({"action":"resume","reason":"Inspected integration state","inspection_evidence":["test:inspection"]})).await,200);
    assert_ne!(lease(&resumed), lease(&expired));
    let stale=f.act(COORD,&resumed,"complete",json!({"lease_id":lease(&expired),"reviewed_commit":A,"resulting_commit":B,"evidence":["test:acceptance"]})).await;
    assert_eq!(stale.0, 409, "old integration lease accepted: {}", stale.1);
    f.complete(&resumed).await;
    f.integrate(&two).await;
}

#[tokio::test]
async fn blockers_preserve_stage_allow_progress_and_gate_delivery() {
    let f = Fixture::new().await;
    let t = f
        .approved(vec![task("blocked", vec![], vec![])])
        .await
        .remove(0);
    let working = f.claim(ALICE, &t).await;
    let blocked = ok(
        f.act(
            ALICE,
            &working,
            "block",
            json!({"lease_id":lease(&working),"reason":"Waiting for validation board"}),
        )
        .await,
        200,
    );
    assert_eq!(blocked["stage"], "working");
    let result = f
        .act(
            ALICE,
            &blocked,
            "submit",
            json!({"lease_id":lease(&blocked),"commit":A,"evidence":["test:validation"]}),
        )
        .await;
    assert_eq!(result.0, 409, "blocked submission succeeded: {}", result.1);
    let renewed = ok(
        f.act(
            ALICE,
            &blocked,
            "renew",
            json!({"lease_id":lease(&blocked)}),
        )
        .await,
        200,
    );
    let unblocked=ok(f.act(ALICE,&renewed,"unblock",json!({"lease_id":lease(&renewed),"blocker_id":renewed["blockers"][0]["id"],"reason":"Board available"})).await,200);
    assert_eq!(unblocked["blockers"], json!([]));
    f.submit(&unblocked).await;
}

#[tokio::test]
async fn explicit_checkout_mappings_resolve_same_project_and_cannot_silently_remap() {
    let f = Fixture::new().await;
    let mut project = f.project.clone();
    for checkout in ["/tmp/qa/main", "/tmp/qa/clone", "/tmp/qa/worktree"] {
        project=ok(post(&f.app,ALICE,&format!("/v1/projects/{}/mappings",f.project_id()),json!({"expected_revision":revision(&project),"machine":ALICE,"checkout_path":checkout})).await,200);
        let resolved = f
            .get(&format!(
                "/v1/projects/resolve?machine={ALICE}&path={checkout}"
            ))
            .await;
        assert_eq!(id(&resolved), f.project_id());
    }
    error(post(&f.app,ALICE,&format!("/v1/projects/{}/mappings",f.project_id()),json!({"expected_revision":revision(&project),"machine":BOB,"checkout_path":"/tmp/qa/spoof"})).await,403,"forbidden");
    let second = ok(
        post(&f.app, COORD, "/v1/projects", json!({"name":"second"})).await,
        201,
    );
    assert_eq!(post(&f.app,ALICE,&format!("/v1/projects/{}/mappings",id(&second)),json!({"expected_revision":revision(&second),"machine":ALICE,"checkout_path":"/tmp/qa/./main/"})).await.0,409);
    error(
        request(
            &f.app,
            Some(ALICE),
            "GET",
            &format!("/v1/projects/resolve?machine={ALICE}&path=/tmp/qa/unmapped"),
            None,
            None,
        )
        .await,
        404,
        "not_found",
    );
}

#[test]
fn store_requires_explicit_initialization_and_preserves_invalid_files() {
    let temp = tempfile::tempdir().unwrap();
    let db = temp.path().join("queue.sqlite");
    assert!(agent_work_server::Store::open(&db).is_err());
    assert!(!db.exists(), "open created competing empty queue");
    agent_work_server::Store::init(&db).unwrap();
    assert!(
        agent_work_server::Store::init(&db).is_err(),
        "init accepted initialized store"
    );
    agent_work_server::Store::open(&db).unwrap();
    let invalid = temp.path().join("nonempty");
    std::fs::write(&invalid, b"do not replace").unwrap();
    assert!(agent_work_server::Store::init(&invalid).is_err());
    assert_eq!(std::fs::read(&invalid).unwrap(), b"do not replace");
}
