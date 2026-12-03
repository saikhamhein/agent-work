//! Independent contract tests through the public HTTP router; all state is temporary.
mod common;
use common::*;
use serde_json::{Value, json};

async fn create(f: &Fixture, title: &str) -> Value {
    ok(post(&f.app, A, "/v1/feedback", json!({"title": title, "description":"Observed on local build; minimal repro", "category":"bug", "source_project_id": f.pid()})).await, 201)
}
fn path(v: &Value, suffix: &str) -> String {
    format!("/v1/feedback/{}{}", id(v), suffix)
}
async fn update(f: &Fixture, v: &Value, actor: &str, mut body: Value) -> (u16, Value) {
    body["expected_revision"] = json!(rev(v));
    post(&f.app, actor, &path(v, "/update"), body).await
}

#[tokio::test]
async fn search_is_service_wide_literal_and_includes_comments_and_terminal_states() {
    let f = Fixture::new().await;
    let a = create(&f, "CaseSensitive token 50%_done").await;
    let b = ok(post(&f.app, B, "/v1/feedback", json!({"title":"Other project", "description":"Different provenance", "category":"docs"})).await,201);
    ok(
        post(
            &f.app,
            B,
            &path(&b, "/comments"),
            json!({"text":"CaseSensitive token in later evidence"}),
        )
        .await,
        201,
    );
    let a = ok(update(&f,&a,B,json!({"status":"implemented", "implementation_ref":"local sha with passing repro", "reason":"Validation: focused repro now passes"})).await,200);
    let b = ok(
        update(
            &f,
            &b,
            A,
            json!({"status":"declined", "reason":"Already documented"}),
        )
        .await,
        200,
    );
    let matches = f.get("/v1/feedback?q=casesensitive%20TOKEN").await;
    assert_eq!(matches["items"], json!([a.clone(), b.clone()]));
    assert_eq!(
        f.get("/v1/feedback?q=%25_").await["items"],
        json!([a.clone()])
    );
    assert_eq!(
        f.get("/v1/feedback?status=declined&category=docs").await["items"],
        json!([b])
    );
    assert_eq!(f.get("/v1/feedback?status=open").await["items"], json!([]));
    let first = f.get("/v1/feedback?limit=1").await;
    let after = first["next_after"].as_i64().unwrap();
    assert!(after > 0);
    assert_eq!(first["items"], json!([a]));
    let second = f.get(&format!("/v1/feedback?limit=1&after={after}")).await;
    assert_eq!(second["items"].as_array().unwrap().len(), 1);
    let end = second["next_after"].as_i64().unwrap();
    assert!(end > after);
    let empty = f.get(&format!("/v1/feedback?after={end}")).await;
    assert_eq!(empty, json!({"items":[],"next_after":end}));
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn concurrent_comments_and_votes_are_retry_safe_and_do_not_change_revision() {
    let mut f = Fixture::new().await;
    let item = create(&f, "Concurrent evidence").await;
    let mut jobs = Vec::new();
    for i in 0..12 {
        let app = f.app.clone();
        let target = path(&item, "/comments");
        jobs.push(tokio::spawn(async move {
            ok(
                request(
                    &app,
                    A,
                    "POST",
                    &target,
                    json!({"text":format!("evidence {i}")}),
                    &format!("comment-{i}"),
                )
                .await,
                201,
            )
        }));
    }
    let mut comments = Vec::new();
    for job in jobs {
        comments.push(job.await.unwrap());
    }
    let mut jobs = Vec::new();
    for i in 0..12 {
        let app = f.app.clone();
        let target = path(&item, "/vote");
        jobs.push(tokio::spawn(async move {
            ok(
                request(&app, A, "POST", &target, json!({}), &format!("vote-{i}")).await,
                200,
            )
        }));
    }
    let mut votes = Vec::new();
    for job in jobs {
        votes.push(job.await.unwrap());
    }
    assert!(votes.iter().all(|v| v == &votes[0]));
    assert_eq!(
        ok(
            request(
                &f.app,
                A,
                "POST",
                &path(&item, "/comments"),
                json!({"text":"evidence 0"}),
                "comment-0"
            )
            .await,
            201
        ),
        comments[0]
    );
    ok(post(&f.app, B, &path(&item, "/vote"), json!({})).await, 200);
    let current = f.get(&path(&item, "")).await;
    assert_eq!(
        (
            rev(&current),
            current["support_count"].as_i64(),
            current["comment_count"].as_i64()
        ),
        (1, Some(2), Some(12))
    );
    let events = f.get(&path(&item, "/events")).await;
    assert_eq!(events["items"].as_array().unwrap().len(), 15);
    for e in events["items"].as_array().unwrap() {
        assert!(e["project_id"].is_null() && e["task_id"].is_null());
        assert_eq!(e["data"]["feedback_id"], item["id"]);
    }
    let mut seen = Vec::new();
    let mut after = 0;
    loop {
        let page = f
            .get(&path(&item, &format!("/comments?limit=2&after={after}")))
            .await;
        let rows = page["items"].as_array().unwrap();
        if rows.is_empty() {
            assert_eq!(page["next_after"], after);
            break;
        }
        assert!(rows.len() <= 2);
        for row in rows {
            let cid = row["id"].as_i64().unwrap();
            assert!(cid > after);
            after = cid;
            seen.push(cid);
        }
        assert_eq!(page["next_after"], after);
    }
    assert_eq!(seen.len(), 12);
    f.restart();
    assert_eq!(f.get(&path(&item, "")).await, current);
    assert_eq!(f.get(&path(&item, "/events")).await, events);
    assert_eq!(
        ok(
            request(
                &f.app,
                A,
                "POST",
                &path(&item, "/vote"),
                json!({}),
                "vote-0"
            )
            .await,
            200
        ),
        votes[0]
    );
}

#[tokio::test]
async fn metadata_cas_rollback_replay_and_links_are_atomic() {
    let mut f = Fixture::new().await;
    let item = create(&f, "CAS metadata").await;
    let task = f.create("Implement feedback", vec![]).await;
    let body = json!({"expected_revision":1,"status":"accepted","reason":"Reproduced", "implementation_task_id":id(&task)});
    let accepted = ok(
        request(
            &f.app,
            B,
            "POST",
            &path(&item, "/update"),
            body.clone(),
            "accept",
        )
        .await,
        200,
    );
    assert_eq!(rev(&accepted), 2);
    error(
        update(
            &f,
            &item,
            A,
            json!({"status":"declined","reason":"Stale review"}),
        )
        .await,
        409,
        "revision_conflict",
    );
    let events = f.get(&path(&item, "/events")).await;
    for bad in [
        json!({"status":"implemented","reason":"Missing evidence"}),
        json!({"implementation_task_id":"not-a-task","reason":"Bad link"}),
    ] {
        assert!((400..500).contains(&update(&f, &accepted, A, bad).await.0));
        assert_eq!(f.get(&path(&item, "")).await, accepted);
        assert_eq!(f.get(&path(&item, "/events")).await, events);
    }
    let implemented=ok(update(&f,&accepted,A,json!({"status":"implemented","reason":"Validation: focused regression passes", "implementation_ref":"local:test-artifact"})).await,200);
    let reopened = ok(
        update(
            &f,
            &implemented,
            B,
            json!({"status":"open","reason":"Found remaining case"}),
        )
        .await,
        200,
    );
    assert_eq!(reopened["implementation_ref"], "local:test-artifact");
    let cleared=ok(update(&f,&reopened,B,json!({"implementation_task_id":null,"implementation_ref":null,"reason":"Different follow-up"})).await,200);
    assert!(cleared["implementation_task_id"].is_null() && cleared["implementation_ref"].is_null());
    f.restart();
    assert_eq!(
        ok(
            request(
                &f.app,
                B,
                "POST",
                &path(&item, "/update"),
                body.clone(),
                "accept"
            )
            .await,
            200
        ),
        accepted
    );
    assert_eq!(f.get(&path(&item, "")).await, cleared);
    let mut changed = body;
    changed["reason"] = json!("changed");
    error(
        request(
            &f.app,
            B,
            "POST",
            &path(&item, "/update"),
            changed,
            "accept",
        )
        .await,
        409,
        "idempotency_conflict",
    );
    let page = f.get(&path(&item, "/events?limit=1")).await;
    let cursor = page["next_after"].as_i64().unwrap();
    let next = f
        .get(&path(&item, &format!("/events?after={cursor}&limit=1")))
        .await;
    assert!(next["items"][0]["id"].as_i64().unwrap() > cursor);
}

#[tokio::test]
async fn duplicate_invariants_preserve_histories_and_never_merge_support() {
    let f = Fixture::new().await;
    let a = create(&f, "canonical").await;
    let b = create(&f, "duplicate copy").await;
    let c = create(&f, "third").await;
    let comment = ok(
        post(
            &f.app,
            B,
            &path(&b, "/comments"),
            json!({"text":"Original independent report"}),
        )
        .await,
        201,
    );
    ok(post(&f.app, B, &path(&b, "/vote"), json!({})).await, 200);
    for target in [id(&b), "missing"] {
        let result = update(
            &f,
            &b,
            A,
            json!({"status":"duplicate","duplicate_of":target,"reason":"Same symptom"}),
        )
        .await;
        assert!((400..500).contains(&result.0));
    }
    let dup = ok(
        update(
            &f,
            &b,
            A,
            json!({"status":"duplicate","duplicate_of":id(&a),"reason":"Verified same cause"}),
        )
        .await,
        200,
    );
    for (item, target) in [(&a, &b), (&a, &c), (&c, &b)] {
        let result=update(&f,item,B,json!({"status":"duplicate","duplicate_of":id(target),"reason":"Invalid chain or cycle"})).await;
        assert!((400..500).contains(&result.0));
    }
    for suffix in ["/comments", "/vote"] {
        let body = if suffix == "/comments" {
            json!({"text":"Follow-up"})
        } else {
            json!({})
        };
        let result = post(&f.app, B, &path(&b, suffix), body).await;
        assert_eq!(result.0, 409, "{}", result.1);
        assert_eq!(
            result.1["error"]["details"]["canonical_feedback_id"],
            a["id"]
        );
    }
    assert_eq!(f.get(&path(&a, "")).await["support_count"], 0);
    assert_eq!(f.get(&path(&b, "")).await["support_count"], 1);
    assert_eq!(
        f.get(&path(&b, "/comments")).await["items"],
        json!([comment])
    );
    assert_eq!(
        f.get(&path(&b, "/events")).await["items"]
            .as_array()
            .unwrap()
            .len(),
        4
    );
    assert_eq!(
        f.get("/v1/feedback?q=duplicate%20copy").await["items"],
        json!([dup.clone()])
    );
    let retarget = ok(
        update(
            &f,
            &dup,
            B,
            json!({"status":"duplicate","duplicate_of":id(&c),"reason":"Better canonical"}),
        )
        .await,
        200,
    );
    let reopen = ok(
        update(
            &f,
            &retarget,
            A,
            json!({"status":"open","reason":"Independent cause"}),
        )
        .await,
        200,
    );
    assert!(reopen["duplicate_of"].is_null());
    ok(
        post(
            &f.app,
            A,
            &path(&b, "/comments"),
            json!({"text":"New evidence after reopening"}),
        )
        .await,
        201,
    );
}

#[tokio::test]
async fn feedback_auth_and_validation_are_enforced_before_cached_replay() {
    let f = Fixture::new().await;
    let item = create(&f, "Auth boundary").await;
    let body = json!({"text":"private retry identity"});
    ok(
        request(
            &f.app,
            A,
            "POST",
            &path(&item, "/comments"),
            body.clone(),
            "auth-replay",
        )
        .await,
        201,
    );
    for route in [
        "/v1/feedback".to_string(),
        path(&item, ""),
        path(&item, "/comments"),
        path(&item, "/events"),
    ] {
        error(
            raw(&f.app, None, "GET", &route, "", None).await,
            401,
            "unauthorized",
        );
        error(
            raw_as(&f.app, Some(B), Some(A), "GET", &route, "", None).await,
            403,
            "forbidden",
        );
        error(
            raw(&f.app, Some(UNREGISTERED), "GET", &route, "", None).await,
            403,
            "forbidden",
        );
    }
    error(
        raw_as(
            &f.app,
            Some(B),
            Some(A),
            "POST",
            &path(&item, "/comments"),
            &body.to_string(),
            Some("auth-replay"),
        )
        .await,
        403,
        "forbidden",
    );
    for q in [
        "limit=0",
        "limit=101",
        "after=-1",
        "after=abc",
        "status=working",
        "category=other",
        "unknown=true",
        "q=%00",
    ] {
        error(
            raw(
                &f.app,
                Some(A),
                "GET",
                &format!("/v1/feedback?{q}"),
                "",
                None,
            )
            .await,
            400,
            "invalid_request",
        );
    }
    for suffix in [
        "/comments?limit=0",
        "/comments?after=-1",
        "/comments?unknown=1",
        "/events?limit=0",
        "/events?after=-1",
        "/events?unknown=1",
    ] {
        error(
            raw(&f.app, Some(A), "GET", &path(&item, suffix), "", None).await,
            400,
            "invalid_request",
        );
    }
    for body in [
        json!({"title":" ","description":"x"}),
        json!({"title":"x","description":" "}),
        json!({"title":"x","description":"x","unexpected":true}),
        json!({"title":"x".repeat(201),"description":"x"}),
        json!({"title":"x","description":"x","source_project_id":"missing"}),
    ] {
        assert!((400..500).contains(&post(&f.app, A, "/v1/feedback", body).await.0));
    }
    for body in [
        json!({"text":" "}),
        json!({"text":"x".repeat(16001)}),
        json!({"text":"x","unexpected":true}),
    ] {
        error(
            post(&f.app, A, &path(&item, "/comments"), body).await,
            400,
            "invalid_request",
        );
    }
    error(
        post(&f.app, A, &path(&item, "/vote"), json!({"weight":2})).await,
        400,
        "invalid_request",
    );
    assert_eq!(f.get(&path(&item, "")).await["comment_count"], 1);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn concurrent_triage_has_one_winner_and_no_lost_revision_or_event() {
    let f = Fixture::new().await;
    let item = create(&f, "Competing reviews").await;
    let (a, b) = tokio::join!(
        update(
            &f,
            &item,
            A,
            json!({"status":"accepted", "reason":"Reproduced"})
        ),
        update(
            &f,
            &item,
            B,
            json!({"status":"declined", "reason":"Contrary evidence"})
        )
    );
    let (winner, loser) = if a.0 == 200 { (a, b) } else { (b, a) };
    let won = ok(winner, 200);
    error(loser, 409, "revision_conflict");
    assert_eq!(rev(&won), 2);
    assert_eq!(f.get(&path(&item, "")).await, won);
    assert_eq!(
        f.get(&path(&item, "/events")).await["items"]
            .as_array()
            .unwrap()
            .len(),
        2
    );
}
