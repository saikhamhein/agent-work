mod common;
use common::*;
use serde_json::json;
use std::sync::Arc;
use tokio::sync::Barrier;

#[tokio::test]
async fn credential_bound_sessions_have_equal_permissions_and_explicit_mappings() {
    let f = Fixture::new().await;
    error(
        raw(&f.app, None, "GET", "/v1/health", "", None).await,
        401,
        "unauthorized",
    );
    error(
        raw(&f.app, Some("wrong-secret"), "GET", "/v1/health", "", None).await,
        401,
        "unauthorized",
    );
    error(
        post(
            &f.app,
            UNREGISTERED,
            "/v1/projects",
            json!({"name":"unregistered"}),
        )
        .await,
        403,
        "forbidden",
    );
    assert_eq!(f.get("/v1/sessions/me").await["id"], A);
    error(
        post(
            &f.app,
            A,
            "/v1/sessions",
            json!({"provider":"codex","machine":A,"session_id":B}),
        )
        .await,
        400,
        "invalid_request",
    );
    error(
        post(
            &f.app,
            A,
            "/v1/sessions",
            json!({"provider":"claude","machine":A}),
        )
        .await,
        409,
        "invalid_state",
    );
    let second = ok(
        post(
            &f.app,
            B,
            "/v1/projects",
            json!({"name":"Created by other equal session"}),
        )
        .await,
        201,
    );
    assert!(second.get("coordinator_session_id").is_none());
    let mut project = f.project.clone();
    for path in ["/tmp/qa/clone", "/tmp/qa/worktree"] {
        project = ok(
            post(
                &f.app,
                A,
                &format!("/v1/projects/{}/mappings", f.pid()),
                json!({"expected_revision":rev(&project),"machine":A,"checkout_path":path}),
            )
            .await,
            200,
        );
        assert_eq!(
            f.get(&format!("/v1/projects/resolve?machine={A}&path={path}"))
                .await["id"],
            f.project["id"]
        );
    }
    error(
        post(
            &f.app,
            B,
            &format!("/v1/projects/{}/mappings", f.pid()),
            json!({"expected_revision":rev(&project),"machine":A,"checkout_path":"/tmp/spoof"}),
        )
        .await,
        403,
        "forbidden",
    );
    error(post(&f.app,A,&format!("/v1/projects/{}/mappings",id(&second)),json!({"expected_revision":rev(&second),"machine":A,"checkout_path":"/tmp/qa/./clone/"})).await,409,"path_conflict");
}

#[tokio::test]
async fn free_creation_owner_progress_and_three_status_lifecycle_need_no_gates() {
    let f = Fixture::new().await;
    let t = ok(
        post(
            &f.app,
            B,
            &format!("/v1/projects/{}/tasks", f.pid()),
            json!({"title":"Free work"}),
        )
        .await,
        201,
    );
    let expected_fields = [
        "id",
        "project_id",
        "title",
        "description",
        "paths",
        "resources",
        "stale_after_seconds",
        "status",
        "owner_session_id",
        "owner_last_seen_at",
        "stale",
        "workspace",
        "summary",
        "blocker",
        "revision",
        "created_at",
        "updated_at",
    ];
    assert_eq!(t.as_object().unwrap().len(), expected_fields.len());
    for field in expected_fields {
        assert!(t.get(field).is_some(), "missing {field}");
    }
    assert_eq!(t["status"], "open");
    assert_eq!(t["paths"], json!([]));
    assert_eq!(t["description"], "");
    for field in [
        "owner_session_id",
        "owner_last_seen_at",
        "workspace",
        "blocker",
    ] {
        assert!(t[field].is_null());
    }
    let working = f.claim(A, &t).await;
    assert_eq!(working["status"], "working");
    assert_eq!(working["owner_session_id"], A);
    error(
        f.act(B, &working, "checkpoint", json!({"summary":"Not my work"}))
            .await,
        403,
        "forbidden",
    );
    error(
        f.act(B, &working, "release", json!({"reason":"Not my work"}))
            .await,
        403,
        "forbidden",
    );
    error(
        f.act(B, &working, "complete", json!({"summary":"Not my work"}))
            .await,
        403,
        "forbidden",
    );
    let progress=ok(f.act(A,&working,"checkpoint",json!({"summary":"Inspecting parser","blocker":"Waiting on a question","workspace":"arbitrary workspace note"})).await,200);
    assert_eq!(progress["blocker"], "Waiting on a question");
    assert_eq!(progress["status"], "working");
    let done = ok(
        f.act(
            A,
            &progress,
            "complete",
            json!({"summary":"Finished without commit or approval fields"}),
        )
        .await,
        200,
    );
    assert_eq!(done["status"], "done");
    assert_eq!(done["owner_session_id"], A);
    assert_eq!(done["workspace"], "arbitrary workspace note");
    assert!(done["blocker"].is_null());
    assert_eq!(done["stale"], false);
    error(
        f.act(A, &done, "checkpoint", json!({"summary":"Terminal write"}))
            .await,
        409,
        "invalid_state",
    );
    error(
        f.act(B, &done, "claim", json!({})).await,
        409,
        "invalid_state",
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn simultaneous_claims_have_one_owner_and_one_event() {
    let f = Fixture::new().await;
    let t = f.create("race", vec!["src"]).await;
    let barrier = Arc::new(Barrier::new(8));
    let mut handles = vec![];
    for index in 0..8 {
        let app = f.app.clone();
        let t = t.clone();
        let barrier = barrier.clone();
        handles.push(tokio::spawn(async move {
            barrier.wait().await;
            post(
                &app,
                if index % 2 == 0 { A } else { B },
                &format!("/v1/tasks/{}/claim", id(&t)),
                json!({"expected_revision":rev(&t)}),
            )
            .await
        }));
    }
    let mut winners = vec![];
    for handle in handles {
        let result = handle.await.unwrap();
        if result.0 == 200 {
            winners.push(result.1);
        } else {
            error(result, 409, "revision_conflict");
        }
    }
    assert_eq!(winners.len(), 1);
    assert_eq!(f.current(&t).await, winners[0]);
    assert_eq!(
        f.events().await["items"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|e| e["kind"] == "task.claimed")
            .count(),
        1
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn conflicting_path_sets_roll_back_atomically_while_disjoint_work_claims_concurrently() {
    let f = Fixture::new().await;
    let held = f.create("held", vec!["src"]).await;
    let overlap = f.create("overlap", vec!["free", "src/a.rs"]).await;
    let independent = f.create("independent", vec!["free"]).await;
    let sibling = f.create("sibling", vec!["src2"]).await;
    let held = f.claim(A, &held).await;
    let before = f.events().await;
    let details = error(
        f.act(B, &overlap, "claim", json!({})).await,
        409,
        "path_conflict",
    );
    assert_eq!(details["error"]["details"]["task_id"], held["id"]);
    assert_eq!(details["error"]["details"]["owner_session_id"], A);
    assert!(details["error"]["details"]["path"].is_string());
    assert_eq!(f.current(&overlap).await, overlap);
    assert_eq!(f.events().await, before);
    let barrier = Arc::new(Barrier::new(2));
    let mut handles = vec![];
    for (actor, t) in [(B, independent), (A, sibling)] {
        let app = f.app.clone();
        let barrier = barrier.clone();
        handles.push(tokio::spawn(async move {
            barrier.wait().await;
            post(
                &app,
                actor,
                &format!("/v1/tasks/{}/claim", id(&t)),
                json!({"expected_revision":rev(&t),"workspace":"shared text"}),
            )
            .await
        }));
    }
    for handle in handles {
        ok(handle.await.unwrap(), 200);
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn concurrent_claims_of_different_overlapping_tasks_grant_one_path_hold() {
    let f = Fixture::new().await;
    for index in 0..4 {
        let parent = format!("race-{index}");
        let child = format!("{parent}/file");
        let one = f.create("parent", vec![&parent]).await;
        let two = f.create("child", vec![&child]).await;
        let original = [one.clone(), two.clone()];
        let barrier = Arc::new(Barrier::new(2));
        let mut handles = vec![];
        for (actor, t) in [(A, one), (B, two)] {
            let app = f.app.clone();
            let barrier = barrier.clone();
            handles.push(tokio::spawn(async move {
                barrier.wait().await;
                post(
                    &app,
                    actor,
                    &format!("/v1/tasks/{}/claim", id(&t)),
                    json!({"expected_revision":rev(&t)}),
                )
                .await
            }));
        }
        let results = [
            handles.remove(0).await.unwrap(),
            handles.remove(0).await.unwrap(),
        ];
        assert_eq!(results.iter().filter(|r| r.0 == 200).count(), 1);
        let loser = results.iter().position(|r| r.0 != 200).unwrap();
        error(results[loser].clone(), 409, "path_conflict");
        assert_eq!(f.current(&original[loser]).await, original[loser]);
    }
}

#[tokio::test]
async fn paths_are_normalized_unique_component_scoped_and_project_scoped() {
    let f = Fixture::new().await;
    for bad in [
        "../escape",
        "src/../escape",
        "/absolute",
        "C:\\absolute",
        "C:relative",
        "\\\\host\\share",
        "a\0b",
        "",
    ] {
        error(
            post(
                &f.app,
                A,
                &format!("/v1/projects/{}/tasks", f.pid()),
                json!({"title":"bad path","paths":[bad]}),
            )
            .await,
            400,
            "invalid_request",
        );
    }
    let t = f
        .create("normalize", vec!["src\\./a//", "src/a", "src", "src/a/b"])
        .await;
    assert_eq!(t["paths"], json!(["src", "src/a", "src/a/b"]));
    let held = f.claim(A, &t).await;
    let overlap = f.create("nested", vec!["src/a/c"]).await;
    error(
        f.act(B, &overlap, "claim", json!({})).await,
        409,
        "path_conflict",
    );
    for path in ["src2", "Src/a"] {
        let t = f.create(path, vec![path]).await;
        f.claim(B, &t).await;
    }
    let other = ok(
        post(&f.app, B, "/v1/projects", json!({"name":"Other project"})).await,
        201,
    );
    let t = f
        .create_in(id(&other), "same path elsewhere", vec!["src/a"])
        .await;
    f.claim(B, &t).await;
    ok(
        f.act(A, &held, "release", json!({"reason":"Continue later"}))
            .await,
        200,
    );
    let root = f.create("whole repo", vec!["."]).await;
    // Another existing working path still prevents the whole-repository claim.
    error(
        f.act(A, &root, "claim", json!({})).await,
        409,
        "path_conflict",
    );
    let other_root = f.create_in(id(&other), "root", vec!["."]).await;
    error(
        f.act(B, &other_root, "claim", json!({})).await,
        409,
        "path_conflict",
    );
}

#[tokio::test]
async fn release_and_completion_free_paths_and_release_clears_owner_notes() {
    let f = Fixture::new().await;
    let one = f.create("one", vec!["."]).await;
    let two = f.create("two", vec!["src/a"]).await;
    let one = f.claim(A, &one).await;
    let one = ok(
        f.act(
            A,
            &one,
            "checkpoint",
            json!({"summary":"Working","blocker":"Advisory only","workspace":"desk"}),
        )
        .await,
        200,
    );
    error(
        f.act(B, &two, "claim", json!({})).await,
        409,
        "path_conflict",
    );
    let open = ok(
        f.act(A, &one, "release", json!({"reason":"Handing off"}))
            .await,
        200,
    );
    assert_eq!(open["status"], "open");
    assert_eq!(open["summary"], "Handing off");
    for field in [
        "owner_session_id",
        "owner_last_seen_at",
        "workspace",
        "blocker",
    ] {
        assert!(open[field].is_null());
    }
    let two = f.claim(B, &two).await;
    let done = ok(
        f.act(B, &two, "complete", json!({"summary":"Done"})).await,
        200,
    );
    assert_eq!(done["owner_session_id"], B);
    f.claim(A, &open).await;
}

#[tokio::test]
async fn staleness_is_advisory_reads_and_other_activity_never_refresh_or_mutate_owner() {
    let mut f = Fixture::new().await;
    let t = f.create("old work", vec!["src"]).await;
    let working = f.claim(A, &t).await;
    f.make_stale(&working);
    f.restart();
    let old = f.current(&working).await;
    assert_eq!(old["stale"], true);
    assert_eq!(rev(&old), rev(&working));
    let events = f.events().await;
    for endpoint in [
        format!("/v1/tasks/{}", id(&t)),
        format!("/v1/projects/{}/context", f.pid()),
        format!("/v1/projects/{}/status", f.pid()),
        format!("/v1/projects/{}/tasks", f.pid()),
    ] {
        f.get(&endpoint).await;
    }
    assert_eq!(f.current(&t).await, old);
    assert_eq!(f.events().await, events);
    let other = f.create("other activity", vec![]).await;
    let other = f.claim(B, &other).await;
    ok(
        f.act(
            B,
            &other,
            "checkpoint",
            json!({"summary":"Other session progress"}),
        )
        .await,
        200,
    );
    assert_eq!(f.current(&t).await, old);
    let overlap = f.create("overlap", vec!["src/a"]).await;
    error(
        f.act(B, &overlap, "claim", json!({})).await,
        409,
        "path_conflict",
    );
    let fresh = ok(
        f.act(
            A,
            &old,
            "checkpoint",
            json!({"summary":"Original owner continues"}),
        )
        .await,
        200,
    );
    assert_eq!(fresh["stale"], false);
    assert_eq!(fresh["owner_session_id"], A);
}

#[tokio::test]
async fn stale_threshold_is_thirty_minutes_and_does_not_write_a_transition() {
    let f = Fixture::new().await;
    let t = f.create("threshold", vec![]).await;
    let t = f.claim(A, &t).await;
    let before = f.events().await;
    let timestamp = (chrono::Utc::now() - chrono::Duration::seconds(1790))
        .to_rfc3339_opts(chrono::SecondsFormat::Secs, true);
    f.set_last_seen(&t, &timestamp);
    assert_eq!(f.current(&t).await["stale"], false);
    let timestamp = (chrono::Utc::now() - chrono::Duration::seconds(1800))
        .to_rfc3339_opts(chrono::SecondsFormat::Secs, true);
    f.set_last_seen(&t, &timestamp);
    let old = f.current(&t).await;
    assert_eq!(old["stale"], true);
    assert_eq!(rev(&old), rev(&t));
    assert_eq!(f.events().await, before);
}

#[tokio::test]
async fn explicit_stale_takeover_keeps_holds_records_reason_and_fences_old_owner() {
    let f = Fixture::new().await;
    let t = f.create("take over", vec!["src"]).await;
    let working = f.claim(A, &t).await;
    error(
        f.act(B, &working, "takeover", json!({"reason":"Fresh ownership"}))
            .await,
        409,
        "not_stale",
    );
    error(
        f.act(A, &working, "takeover", json!({"reason":"Self"}))
            .await,
        409,
        "ownership_conflict",
    );
    let working = ok(
        f.act(
            A,
            &working,
            "checkpoint",
            json!({"summary":"Old progress","blocker":"Old blocker","workspace":"old workspace"}),
        )
        .await,
        200,
    );
    f.make_stale(&working);
    let old = f.current(&working).await;
    error(
        f.act(B, &old, "takeover", json!({"reason":" "})).await,
        400,
        "invalid_request",
    );
    let takeover_path = format!("/v1/tasks/{}/takeover", id(&old));
    let takeover_body =
        json!({"expected_revision":rev(&old),"reason":"Inspected old workspace; continue"});
    let original = request(
        &f.app,
        B,
        "POST",
        &takeover_path,
        takeover_body.clone(),
        "takeover-retry",
    )
    .await;
    let transferred = ok(original.clone(), 200);
    assert_eq!(transferred["owner_session_id"], B);
    assert_eq!(transferred["stale"], false);
    assert_eq!(transferred["summary"], "");
    assert!(transferred["blocker"].is_null());
    assert!(transferred["workspace"].is_null());
    error(
        f.act(A, &old, "checkpoint", json!({"summary":"Old revision"}))
            .await,
        409,
        "revision_conflict",
    );
    error(
        f.act(
            A,
            &transferred,
            "checkpoint",
            json!({"summary":"Superseded owner"}),
        )
        .await,
        403,
        "forbidden",
    );
    let overlap = f.create("overlap", vec!["src/a"]).await;
    error(
        f.act(A, &overlap, "claim", json!({})).await,
        409,
        "path_conflict",
    );
    let events = f.events().await;
    let e = events["items"]
        .as_array()
        .unwrap()
        .iter()
        .find(|e| e["kind"] == "task.taken_over")
        .unwrap();
    assert_eq!(e["data"]["previous_owner_session_id"], A);
    assert_eq!(e["data"]["reason"], "Inspected old workspace; continue");
    f.make_stale(&transferred);
    let stale = f.current(&transferred).await;
    let events = f.events().await;
    assert_eq!(
        request(
            &f.app,
            B,
            "POST",
            &takeover_path,
            takeover_body,
            "takeover-retry"
        )
        .await,
        original
    );
    assert_eq!(f.current(&transferred).await, stale);
    assert_eq!(f.events().await, events);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn stale_owner_checkpoint_and_takeover_serialize_and_fence_the_loser() {
    let f = Fixture::new().await;
    for index in 0..6 {
        let t = f.create(&format!("race {index}"), vec![]).await;
        let t = f.claim(A, &t).await;
        f.make_stale(&t);
        let barrier = Arc::new(Barrier::new(2));
        let mut handles = vec![];
        for (actor, action, body) in [
            (
                A,
                "checkpoint",
                json!({"summary":"Original owner active","expected_revision":rev(&t)}),
            ),
            (
                B,
                "takeover",
                json!({"reason":"Inspected abandoned work","expected_revision":rev(&t)}),
            ),
        ] {
            let app = f.app.clone();
            let path = format!("/v1/tasks/{}/{action}", id(&t));
            let barrier = barrier.clone();
            handles.push(tokio::spawn(async move {
                barrier.wait().await;
                (actor, post(&app, actor, &path, body).await)
            }));
        }
        let results = [
            handles.remove(0).await.unwrap(),
            handles.remove(0).await.unwrap(),
        ];
        let winner = results
            .iter()
            .find(|(_, r)| r.0 == 200)
            .expect("one winner");
        assert_eq!(results.iter().filter(|(_, r)| r.0 == 200).count(), 1);
        let loser = results.iter().find(|(_, r)| r.0 != 200).unwrap();
        error(loser.1.clone(), 409, "revision_conflict");
        let current = f.current(&t).await;
        assert_eq!(current["owner_session_id"], winner.0);
        assert_eq!(rev(&current), rev(&t) + 1);
        assert_eq!(current["stale"], false);
    }
}

#[tokio::test]
async fn persisted_idempotency_binds_actor_path_and_canonical_body_without_new_events() {
    let mut f = Fixture::new().await;
    let path = format!("/v1/projects/{}/tasks", f.pid());
    let body = json!({"title":"retry","description":"Same body"});
    let first = request(&f.app, A, "POST", &path, body.clone(), "stable-key").await;
    let t = ok(first.clone(), 201);
    let events = f.events().await;
    f.restart();
    assert_eq!(
        raw(
            &f.app,
            Some(A),
            "POST",
            &path,
            "{\"description\":\"Same body\",\"title\":\"retry\"}",
            Some("stable-key")
        )
        .await,
        first
    );
    assert_eq!(f.events().await, events);
    error(
        request(
            &f.app,
            A,
            "POST",
            &path,
            json!({"title":"changed"}),
            "stable-key",
        )
        .await,
        409,
        "idempotency_conflict",
    );
    error(
        request(
            &f.app,
            A,
            "POST",
            &format!("/v1/tasks/{}/claim", id(&t)),
            json!({"expected_revision":rev(&t)}),
            "stable-key",
        )
        .await,
        409,
        "idempotency_conflict",
    );
    let other = ok(
        request(&f.app, B, "POST", &path, body, "stable-key").await,
        201,
    );
    assert_ne!(id(&other), id(&t));
    let claim_path = format!("/v1/tasks/{}/claim", id(&t));
    let claim_body = json!({"expected_revision":rev(&t)});
    let original = request(
        &f.app,
        A,
        "POST",
        &claim_path,
        claim_body.clone(),
        "claim-retry",
    )
    .await;
    let working = ok(original.clone(), 200);
    let progress = ok(
        f.act(
            A,
            &working,
            "checkpoint",
            json!({"summary":"Newer progress"}),
        )
        .await,
        200,
    );
    assert_eq!(
        request(&f.app, A, "POST", &claim_path, claim_body, "claim-retry").await,
        original
    );
    assert_eq!(f.current(&t).await, progress);
}

#[tokio::test]
async fn failed_requests_are_not_cached_and_mutations_require_keys_revisions_valid_json() {
    let f = Fixture::new().await;
    let t = f.create("validation", vec![]).await;
    let path = format!("/v1/tasks/{}/claim", id(&t));
    error(
        raw(&f.app, Some(A), "POST", &path, "{broken", Some("bad")).await,
        400,
        "invalid_request",
    );
    error(
        raw(&f.app, Some(A), "POST", &path, "{}", Some("missing-rev")).await,
        400,
        "invalid_request",
    );
    error(
        raw(
            &f.app,
            Some(A),
            "POST",
            &path,
            &json!({"expected_revision":rev(&t)}).to_string(),
            None,
        )
        .await,
        400,
        "invalid_request",
    );
    let mismatch = error(
        request(
            &f.app,
            A,
            "POST",
            &path,
            json!({"expected_revision":99}),
            "failed-key",
        )
        .await,
        409,
        "revision_conflict",
    );
    assert_eq!(mismatch["error"]["details"]["current_revision"], rev(&t));
    ok(
        request(
            &f.app,
            A,
            "POST",
            &path,
            json!({"expected_revision":rev(&t)}),
            "failed-key",
        )
        .await,
        200,
    );
}

#[tokio::test]
async fn restart_preserves_progress_blockers_history_and_context_owner_metadata() {
    let mut f = Fixture::new().await;
    let t = f.create("visible task", vec!["src/a"]).await;
    let t = f.claim(B, &t).await;
    let t = ok(
        f.act(
            B,
            &t,
            "checkpoint",
            json!({"summary":"Investigating","blocker":"Waiting for answer","workspace":"desk"}),
        )
        .await,
        200,
    );
    let events = f.events().await;
    f.restart();
    assert_eq!(f.current(&t).await, t);
    assert_eq!(f.events().await, events);
    let context = f.get(&format!("/v1/projects/{}/context", f.pid())).await;
    assert_eq!(
        context
            .as_object()
            .unwrap()
            .keys()
            .cloned()
            .collect::<Vec<_>>(),
        vec![
            "client_update",
            "latest_event_id",
            "project",
            "session",
            "sessions",
            "tasks"
        ]
    );
    assert_eq!(context["tasks"], json!([t]));
    assert_eq!(
        context["sessions"]
            .as_array()
            .unwrap()
            .iter()
            .map(id)
            .collect::<Vec<_>>(),
        vec![A, B]
    );
    assert_eq!(context["sessions"][1]["provider"], "codex");
    assert_eq!(context["sessions"][1]["machine"], B);
    let items = events["items"].as_array().unwrap();
    assert!(
        items
            .windows(2)
            .all(|p| p[0]["id"].as_i64().unwrap() < p[1]["id"].as_i64().unwrap())
    );
    let last = items.last().unwrap();
    assert_eq!(last["kind"], "task.checkpointed");
    assert!(last["data"].get("expected_revision").is_none());
    assert_eq!(last["data"]["summary"], "Investigating");
    let cursor = events["next_after"].as_i64().unwrap();
    assert_eq!(context["latest_event_id"], cursor);
    assert_eq!(
        f.get(&format!("/v1/projects/{}/events?after={cursor}", f.pid()))
            .await,
        json!({"items":[],"next_after":cursor})
    );
    error(
        raw(
            &f.app,
            Some(A),
            "GET",
            &format!("/v1/projects/{}/tasks?status=review", f.pid()),
            "",
            None,
        )
        .await,
        400,
        "invalid_request",
    );
}

#[tokio::test]
async fn removed_routes_and_obsolete_input_fields_have_no_compatibility_surface() {
    let f = Fixture::new().await;
    let t = f.create("removed routes", vec![]).await;
    for path in [
        format!("/v1/projects/{}/plans", f.pid()),
        format!("/v1/projects/{}/ready", f.pid()),
        "/v1/plans/obsolete".into(),
    ] {
        error(
            raw(&f.app, Some(A), "GET", &path, "", None).await,
            404,
            "not_found",
        );
    }
    for action in [
        "renew",
        "review/claim",
        "review/decide",
        "submit",
        "integrate",
        "recover",
        "dependencies",
        "block",
        "handoff",
        "comment",
    ] {
        error(f.act(A, &t, action, json!({})).await, 404, "not_found");
    }
    for (field, value) in [
        ("dependencies", json!([])),
        ("priority", json!(1)),
        ("acceptance_criteria", json!(["old gate"])),
    ] {
        let mut body = json!({"title":"reject removed field"});
        body[field] = value;
        error(
            post(&f.app, A, &format!("/v1/projects/{}/tasks", f.pid()), body).await,
            400,
            "invalid_request",
        );
    }
}

#[test]
fn missing_old_unknown_and_existing_stores_are_refused_without_mutation() {
    use agent_work_server::Store;
    let temp = tempfile::tempdir().unwrap();
    let missing = temp.path().join("missing.sqlite");
    assert!(Store::open(&missing).is_err());
    assert!(!missing.exists());
    for version in [1, 2, 999] {
        let path = temp.path().join(format!("schema-{version}.sqlite"));
        {
            let db = rusqlite::Connection::open(&path).unwrap();
            db.execute_batch(&format!("CREATE TABLE old_data(value TEXT); INSERT INTO old_data VALUES('preserve'); PRAGMA user_version={version};")).unwrap();
        }
        let before = std::fs::read(&path).unwrap();
        assert!(Store::open(&path).is_err());
        assert!(Store::init(&path).is_err());
        assert_eq!(std::fs::read(&path).unwrap(), before);
    }
    let fresh = temp.path().join("fresh.sqlite");
    Store::init(&fresh).unwrap();
    let db = rusqlite::Connection::open(&fresh).unwrap();
    assert_eq!(
        db.pragma_query_value(None, "user_version", |r| r.get::<_, i64>(0))
            .unwrap(),
        3
    );
    assert!(Store::init(&fresh).is_err());
    Store::open(&fresh).unwrap();
}

#[test]
fn configuration_accepts_equal_sessions_and_rejects_the_removed_role_field() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("server.toml");
    let valid = format!(
        "listen = \"127.0.0.1:8790\"\ndatabase = {:?}\n[[tokens]]\nname = \"qa\"\nsha256 = \"{}\"\nmachine = \"qa\"\n",
        temp.path().join("board.sqlite").to_str().unwrap(),
        "a".repeat(64)
    );
    std::fs::write(&path, &valid).unwrap();
    assert!(agent_work_server::Config::load(&path).is_ok());
    std::fs::write(&path, format!("{valid}coordinator = false\n")).unwrap();
    assert!(
        agent_work_server::Config::load(&path).is_err(),
        "removed role field remains accepted"
    );
}
