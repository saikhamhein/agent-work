mod common;
use common::*;
use serde_json::json;

#[tokio::test]
async fn every_delivery_gate_requires_nonempty_evidence() {
    let f = Fixture::new().await;
    let t = f
        .approved(vec![task("evidence", vec![], vec![])])
        .await
        .remove(0);
    let working = f.claim(ALICE, &t).await;
    for evidence in [json!([]), json!([" "])] {
        error(
            f.act(
                ALICE,
                &working,
                "submit",
                json!({"lease_id":lease(&working),"commit":A,"evidence":evidence}),
            )
            .await,
            400,
            "invalid_request",
        );
    }
    assert_eq!(f.task(&working).await, working);
    let submitted = f.submit(&working).await;
    let reviewing = ok(
        f.act(REVIEWER, &submitted, "review/claim", json!({"commit":A}))
            .await,
        200,
    );
    for (summary, evidence) in [("", json!(["test:review"])), ("Reviewed", json!([]))] {
        error(f.act(REVIEWER,&reviewing,"review/decide",json!({"lease_id":lease(&reviewing),"commit":A,"decision":"approved","summary":summary,"evidence":evidence})).await,400,"invalid_request");
    }
    assert_eq!(f.task(&reviewing).await, reviewing);
}

#[tokio::test]
async fn ownership_cannot_be_bypassed_with_a_task_id_or_someone_elses_lease() {
    let f = Fixture::new().await;
    let ts = f
        .approved(vec![
            task("alice", vec![], vec![]),
            task("bob", vec![], vec![]),
        ])
        .await;
    let alice = f.claim(ALICE, &ts[0]).await;
    let bob = f.claim(BOB, &ts[1]).await;
    for (actor, target, lease_id) in [
        (BOB, &alice, lease(&alice)),
        (ALICE, &bob, lease(&alice)),
        (ALICE, &alice, lease(&bob)),
    ] {
        let result=f.act(actor,target,"checkpoint",json!({"lease_id":lease_id,"summary":"Spoofed ownership","decisions":[],"next_steps":[],"evidence":[],"current_commit":A})).await;
        assert!(
            matches!(result.0, 403 | 409),
            "ownership bypass succeeded: {}",
            result.1
        );
        assert!(
            result.1["error"]["code"].is_string(),
            "not structured conflict: {}",
            result.1
        );
    }
    assert_eq!(f.task(&alice).await, alice);
    assert_eq!(f.task(&bob).await, bob);
}

#[tokio::test]
async fn workspace_is_exclusive_and_machine_cannot_be_spoofed() {
    let f = Fixture::new().await;
    let ts = f
        .approved(vec![
            task("one", vec![], vec![]),
            task("two", vec![], vec![]),
        ])
        .await;
    let held = f.claim(ALICE, &ts[0]).await;
    let result = f
        .act(
            ALICE,
            &ts[1],
            "claim",
            json!({"workspace":held["workspace"]}),
        )
        .await;
    assert_eq!(result.0, 409, "active workspace reused: {}", result.1);
    error(
        f.act(
            BOB,
            &ts[1],
            "claim",
            json!({"workspace":workspace(ALICE,"spoofed-machine")}),
        )
        .await,
        403,
        "forbidden",
    );
    assert_eq!(f.task(&ts[1]).await, ts[1]);
    f.claim(BOB, &ts[1]).await;
}

#[tokio::test]
async fn ready_order_is_priority_then_creation_and_excludes_blockers_and_reservations() {
    let f = Fixture::new().await;
    let mut high = task("high", vec![], vec![]);
    high["priority"] = json!(100);
    let ts = f
        .approved(vec![
            task("earlier", vec![], vec![]),
            high,
            task("later", vec![], vec![]),
            task("blocked", vec![], vec![]),
            task("held", vec![named("qa:ready-board")], vec![]),
            task("conflicting", vec![named("qa:ready-board")], vec![]),
        ])
        .await;
    ok(
        f.act(
            COORD,
            &ts[3],
            "block",
            json!({"reason":"Awaiting approval detail"}),
        )
        .await,
        200,
    );
    f.claim(ALICE, &ts[4]).await;
    let ready = f
        .get(&format!("/v1/projects/{}/ready", f.project_id()))
        .await;
    let ids = ready["items"]
        .as_array()
        .unwrap()
        .iter()
        .map(id)
        .collect::<Vec<_>>();
    assert_eq!(ids, vec![id(&ts[1]), id(&ts[0]), id(&ts[2])]);
}

#[tokio::test]
async fn dependency_replacement_rejects_cross_project_edges_and_worker_mutations() {
    let f = Fixture::new().await;
    let local = f
        .approved(vec![task("local", vec![], vec![])])
        .await
        .remove(0);
    let second = ok(
        post(
            &f.app,
            COORD,
            "/v1/projects",
            json!({"name":"different dependency project"}),
        )
        .await,
        201,
    );
    let other_plan = f
        .propose_in(id(&second), vec![task("foreign", vec![], vec![])])
        .await;
    let other = f.tasks_for(&other_plan).await.remove(0);
    let edge = json!({"dependencies":[id(&other)],"reason":"Cross-project edge"});
    assert_eq!(f.act(COORD, &local, "dependencies", edge).await.0, 400);
    error(
        f.act(
            ALICE,
            &local,
            "dependencies",
            json!({"dependencies":[],"reason":"worker rewriting scope"}),
        )
        .await,
        403,
        "forbidden",
    );
    assert_eq!(f.task(&local).await, local);
}

#[tokio::test]
async fn recovery_needs_inspection_and_abandonment_releases_the_hold() {
    let f = Fixture::new().await;
    let ts = f
        .approved(vec![
            task("interrupted", vec![named("qa:recover-board")], vec![]),
            task("waiting", vec![named("qa:recover-board")], vec![]),
        ])
        .await;
    let working = f.claim(ALICE, &ts[0]).await;
    f.expire(&working);
    let expired = f.task(&working).await;
    error(
        f.act(
            COORD,
            &expired,
            "recover",
            json!({"action":"abandon","reason":"Safe to abandon","inspection_evidence":[]}),
        )
        .await,
        400,
        "invalid_request",
    );
    assert_eq!(f.task(&expired).await, expired);
    let abandoned=ok(f.act(COORD,&expired,"recover",json!({"action":"abandon","reason":"Inspected work and safely released resources","inspection_evidence":["test:workspace-inspection"]})).await,200);
    assert_eq!(abandoned["stage"], "ready");
    assert!(abandoned["owner_session_id"].is_null());
    assert!(abandoned["workspace"].is_null());
    assert!(abandoned["lease"].is_null());
    f.claim(BOB, &ts[1]).await;
}

#[tokio::test]
async fn checkpoint_and_append_only_history_survive_service_reopen() {
    let mut f = Fixture::new().await;
    let t = f
        .approved(vec![task(
            "persistent",
            vec![path("src", "directory")],
            vec![],
        )])
        .await
        .remove(0);
    let working = f.claim(ALICE, &t).await;
    let checkpoint=ok(f.act(ALICE,&working,"checkpoint",json!({"lease_id":lease(&working),"summary":"Parser implemented","decisions":["Keep exact matching"],"next_steps":["Independent review"],"evidence":["test:validation-log"],"current_commit":B})).await,200);
    let events = f.events().await;
    let event_items = events["items"].as_array().unwrap();
    assert!(
        event_items
            .windows(2)
            .all(|p| p[0]["id"].as_i64().unwrap() < p[1]["id"].as_i64().unwrap())
    );
    f.restart();
    assert_eq!(f.task(&checkpoint).await, checkpoint);
    assert_eq!(f.events().await, events);
    let cursor = events["next_after"].as_i64().unwrap();
    let empty = f
        .get(&format!(
            "/v1/projects/{}/events?after={cursor}",
            f.project_id()
        ))
        .await;
    assert_eq!(empty["items"], json!([]));
    assert_eq!(empty["next_after"], cursor);
    let context = f
        .get(&format!("/v1/projects/{}/context", f.project_id()))
        .await;
    assert_eq!(context["latest_event_id"], cursor);
    assert!(
        context["tasks"]
            .as_array()
            .unwrap()
            .iter()
            .any(|t| t == &checkpoint)
    );
}
