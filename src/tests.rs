use crate::*;
use axum::{
    Router,
    body::{Body, to_bytes},
    http::Request,
};
use rusqlite::Connection;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::path::PathBuf;
use tempfile::TempDir;
use tower::ServiceExt;

struct Fixture {
    _dir: TempDir,
    path: PathBuf,
    config: Config,
    app: Router,
    project: String,
}
fn config(path: PathBuf) -> Config {
    Config {
        listen: "127.0.0.1:8790".parse().unwrap(),
        database: path,
        tokens: ["alice", "bob", "carol", "unregistered"]
            .into_iter()
            .map(|id| Token {
                name: id.into(),
                sha256: format!("{:x}", Sha256::digest(id.as_bytes())),
                machine: id.into(),
            })
            .collect(),
    }
}
async fn request(
    app: &Router,
    actor: &str,
    method: &str,
    path: &str,
    body: Value,
    key: Option<&str>,
) -> (u16, Value) {
    let mut req = Request::builder()
        .method(method)
        .uri(path)
        .header("authorization", format!("Bearer {actor}"))
        .header("x-agent-session", actor)
        .header("content-type", "application/json");
    if let Some(key) = key {
        req = req.header("idempotency-key", key);
    }
    let response = app
        .clone()
        .oneshot(
            req.body(Body::from(serde_json::to_vec(&body).unwrap()))
                .unwrap(),
        )
        .await
        .unwrap();
    let status = response.status().as_u16();
    let bytes = to_bytes(response.into_body(), usize::MAX).await.unwrap();
    (status, serde_json::from_slice(&bytes).unwrap())
}
async fn post(app: &Router, actor: &str, path: &str, body: Value) -> (u16, Value) {
    request(
        app,
        actor,
        "POST",
        path,
        body,
        Some(&uuid::Uuid::new_v4().to_string()),
    )
    .await
}
async fn get(app: &Router, actor: &str, path: &str) -> Value {
    let (s, v) = request(app, actor, "GET", path, json!({}), None).await;
    assert_eq!(s, 200, "{v}");
    v
}
fn ok(result: (u16, Value), status: u16) -> Value {
    assert_eq!(result.0, status, "{}", result.1);
    result.1
}
fn err(result: (u16, Value), status: u16, code: &str) {
    assert_eq!(result.0, status, "{}", result.1);
    assert_eq!(result.1["error"]["code"], code);
}
impl Fixture {
    async fn new() -> Self {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("work.sqlite");
        Store::init(&path).unwrap();
        let config = config(path.clone());
        let app = router(config.clone(), Store::open(&path).unwrap());
        for actor in ["alice", "bob", "carol"] {
            ok(post(&app,actor,"/v1/sessions",json!({"provider":"codex","machine":actor,"native_chat_id":format!("chat:{actor}")})).await,201);
        }
        let p = ok(
            post(&app, "alice", "/v1/projects", json!({"name":"shared"})).await,
            201,
        );
        Self {
            _dir: dir,
            path,
            config,
            app,
            project: p["id"].as_str().unwrap().into(),
        }
    }
    async fn create(&self, paths: Value) -> Value {
        ok(
            post(
                &self.app,
                "alice",
                &format!("/v1/projects/{}/tasks", self.project),
                json!({"title":"work","paths":paths}),
            )
            .await,
            201,
        )
    }
    async fn task(&self, t: &Value) -> Value {
        get(
            &self.app,
            "alice",
            &format!("/v1/tasks/{}", t["id"].as_str().unwrap()),
        )
        .await
    }
    async fn action(&self, actor: &str, t: &Value, action: &str, mut body: Value) -> (u16, Value) {
        body["expected_revision"] = t["revision"].clone();
        post(
            &self.app,
            actor,
            &format!("/v1/tasks/{}/{action}", t["id"].as_str().unwrap()),
            body,
        )
        .await
    }
    fn stale(&self, t: &Value) {
        let db = Connection::open(&self.path).unwrap();
        db.execute("UPDATE tasks SET body=json_set(body,'$.owner_last_seen_at','2000-01-01T00:00:00Z') WHERE id=?1",[t["id"].as_str().unwrap()]).unwrap();
    }
    fn stored(&self, t: &Value) -> String {
        Connection::open(&self.path)
            .unwrap()
            .query_row(
                "SELECT body FROM tasks WHERE id=?1",
                [t["id"].as_str().unwrap()],
                |r| r.get(0),
            )
            .unwrap()
    }
    async fn events(&self) -> Value {
        get(
            &self.app,
            "alice",
            &format!("/v1/projects/{}/events", self.project),
        )
        .await
    }
}

#[tokio::test]
async fn summary_counts_all_projects_and_groups_current_claims() {
    let f = Fixture::new().await;
    let shared = get(&f.app, "alice", &format!("/v1/projects/{}", f.project)).await;
    let other = ok(
        post(&f.app, "alice", "/v1/projects", json!({"name":"other"})).await,
        201,
    );
    let empty = ok(
        post(&f.app, "alice", "/v1/projects", json!({"name":"empty"})).await,
        201,
    );
    let other_tasks = format!("/v1/projects/{}/tasks", other["id"].as_str().unwrap());

    f.create(json!([])).await;
    let abandoned = f.create(json!([])).await;
    ok(
        f.action("bob", &abandoned, "cancel", json!({"reason":"duplicate"}))
            .await,
        200,
    );
    let done = f.create(json!([])).await;
    let done = ok(f.action("alice", &done, "claim", json!({})).await, 200);
    ok(
        f.action("alice", &done, "complete", json!({"summary":"finished"}))
            .await,
        200,
    );

    let overdue = f.create(json!([])).await;
    let overdue = ok(f.action("bob", &overdue, "claim", json!({})).await, 200);
    ok(
        f.action(
            "bob",
            &overdue,
            "checkpoint",
            json!({"summary":"waiting","blocker":"need input"}),
        )
        .await,
        200,
    );
    f.stale(&overdue);
    let overdue = f.task(&overdue).await;
    let stored = f.stored(&overdue);
    let events = f.events().await;

    let fresh = ok(
        post(&f.app, "alice", &other_tasks, json!({"title":"fresh"})).await,
        201,
    );
    let fresh = ok(f.action("bob", &fresh, "claim", json!({})).await, 200);
    let second_owner = ok(
        post(
            &f.app,
            "alice",
            &other_tasks,
            json!({"title":"second owner"}),
        )
        .await,
        201,
    );
    let second_owner = ok(
        f.action("carol", &second_owner, "claim", json!({})).await,
        200,
    );

    let summary = get(&f.app, "alice", "/v1/summary").await;
    assert!(chrono::DateTime::parse_from_rfc3339(summary["as_of"].as_str().unwrap()).is_ok());
    assert_eq!(
        summary["totals"],
        json!({"open":1,"working":3,"done":1,"cancelled":1,"blocked":1,"stale":1})
    );
    let projects = summary["projects"].as_array().unwrap();
    assert_eq!(projects.len(), 3);
    for (project, counts) in [
        (
            shared,
            json!({"open":1,"working":1,"done":1,"cancelled":1,"blocked":1,"stale":1}),
        ),
        (
            other,
            json!({"open":0,"working":2,"done":0,"cancelled":0,"blocked":0,"stale":0}),
        ),
        (
            empty,
            json!({"open":0,"working":0,"done":0,"cancelled":0,"blocked":0,"stale":0}),
        ),
    ] {
        assert!(projects.contains(&json!({"project":project,"counts":counts})));
    }
    let mut bob_tasks = [overdue.clone(), fresh];
    bob_tasks.sort_by(|left, right| {
        let left_key = (left["created_at"].as_str(), left["id"].as_str());
        let right_key = (right["created_at"].as_str(), right["id"].as_str());
        left_key.cmp(&right_key)
    });
    assert_eq!(
        summary["owners"],
        json!([
            {"session": get(&f.app, "bob", "/v1/sessions/me").await, "tasks":bob_tasks},
            {"session": get(&f.app, "carol", "/v1/sessions/me").await, "tasks":[second_owner]}
        ])
    );
    assert_eq!(f.stored(&overdue), stored);
    assert_eq!(f.events().await, events);
}

#[tokio::test]
async fn ownership_visibility_progress_release_and_completion() {
    let f = Fixture::new().await;
    let t = f.create(json!(["src/a"])).await;
    assert_eq!(t["status"], "open");
    assert!(t["owner_session_id"].is_null());
    assert_eq!(t["description"], "");
    assert_eq!(t["summary"], "");
    assert_eq!(t.as_object().unwrap().len(), 17);
    let t = ok(
        f.action(
            "alice",
            &t,
            "claim",
            json!({"workspace":"any workspace text"}),
        )
        .await,
        200,
    );
    assert_eq!(t["status"], "working");
    assert_eq!(t["owner_session_id"], "alice");
    err(
        f.action("bob", &t, "checkpoint", json!({"summary":"spoof"}))
            .await,
        403,
        "forbidden",
    );
    let t = ok(
        f.action(
            "alice",
            &t,
            "checkpoint",
            json!({"summary":"investigating","blocker":"waiting"}),
        )
        .await,
        200,
    );
    assert_eq!(t["blocker"], "waiting");
    let context = get(
        &f.app,
        "bob",
        &format!("/v1/projects/{}/context", f.project),
    )
    .await;
    assert_eq!(context.as_object().unwrap().len(), 6);
    assert_eq!(context["client_update"]["approval_required"], true);
    assert_eq!(context["sessions"].as_array().unwrap().len(), 2);
    assert_eq!(context["sessions"][0]["id"], "alice");
    assert_eq!(context["sessions"][1]["id"], "bob");
    assert_eq!(context["tasks"][0], t);
    let t = ok(
        f.action("alice", &t, "release", json!({"reason":"handoff"}))
            .await,
        200,
    );
    assert_eq!(t["status"], "open");
    assert!(t["owner_last_seen_at"].is_null());
    assert!(t["workspace"].is_null());
    assert!(t["blocker"].is_null());
    let t = ok(f.action("bob", &t, "claim", json!({})).await, 200);
    let t = ok(
        f.action("bob", &t, "complete", json!({"summary":"finished"}))
            .await,
        200,
    );
    assert_eq!(t["status"], "done");
    assert_eq!(t["owner_session_id"], "bob");
    assert_eq!(t["stale"], false);
    assert_eq!(t["summary"], "finished");
    err(
        f.action("bob", &t, "checkpoint", json!({"summary":"again"}))
            .await,
        409,
        "invalid_state",
    );
    let other = f.create(json!(["src/a/sub"])).await;
    ok(f.action("alice", &other, "claim", json!({})).await, 200);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn simultaneous_claims_are_atomic_and_paths_hold_until_release() {
    let f = Fixture::new().await;
    let t = f.create(json!(["src"])).await;
    let app2 = router(f.config.clone(), Store::open(&f.path).unwrap());
    let path = format!("/v1/tasks/{}/claim", t["id"].as_str().unwrap());
    let body = json!({"expected_revision":t["revision"]});
    let (a, b) = tokio::join!(
        post(&f.app, "alice", &path, body.clone()),
        post(&app2, "bob", &path, body)
    );
    assert_eq!([a.0, b.0].iter().filter(|s| **s == 200).count(), 1);
    assert_eq!([a.0, b.0].iter().filter(|s| **s == 409).count(), 1);
    let blocked = f.create(json!(["src/a"])).await;
    let result = f.action("carol", &blocked, "claim", json!({})).await;
    assert_eq!(result.1["error"]["details"]["task_id"], t["id"]);
    assert_eq!(result.1["error"]["details"]["path"], "src");
    let hint = result.1["error"]["message"].as_str().unwrap();
    for part in [t["id"].as_str().unwrap(), "disjoint", "--paths", "release"] {
        assert!(hint.contains(part), "{hint}");
    }
    err(result, 409, "path_conflict");
    assert_eq!(f.task(&blocked).await, blocked);
    let disjoint = f.create(json!(["src2/a"])).await;
    ok(f.action("carol", &disjoint, "claim", json!({})).await, 200);
    let events = f.events().await;
    assert_eq!(
        events["items"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|e| e["task_id"] == t["id"] && e["kind"] == "task.claimed")
            .count(),
        1
    );
}

#[tokio::test]
async fn stale_is_advisory_reads_are_pure_and_takeover_fences_previous_owner() {
    let f = Fixture::new().await;
    let t = f.create(json!(["src"])).await;
    let t = ok(f.action("alice", &t, "claim", json!({})).await, 200);
    err(
        f.action("bob", &t, "takeover", json!({"reason":"inspected"}))
            .await,
        409,
        "not_stale",
    );
    f.stale(&t);
    let before = f.stored(&t);
    let events = f.events().await;
    let t = f.task(&t).await;
    assert_eq!(t["stale"], true);
    for endpoint in ["context", "status", "tasks"] {
        get(
            &f.app,
            "bob",
            &format!("/v1/projects/{}/{endpoint}", f.project),
        )
        .await;
    }
    let claim = f.action("bob", &t, "claim", json!({})).await;
    let hint = claim.1["error"]["message"].as_str().unwrap();
    for part in [
        "alice",
        "history",
        "takeover",
        "--expected-revision",
        "--reason",
    ] {
        assert!(hint.contains(part), "{hint}");
    }
    assert_eq!(
        claim.1["error"]["details"]["current_revision"],
        t["revision"]
    );
    err(claim, 409, "invalid_state");
    assert_eq!(before, f.stored(&t));
    assert_eq!(f.events().await, events);
    let blocked = f.create(json!(["src/a"])).await;
    err(
        f.action("bob", &blocked, "claim", json!({})).await,
        409,
        "path_conflict",
    );
    let t = ok(
        f.action(
            "alice",
            &t,
            "checkpoint",
            json!({"summary":"still working","blocker":"needs board"}),
        )
        .await,
        200,
    );
    assert_eq!(t["stale"], false);
    f.stale(&t);
    let t = f.task(&t).await;
    err(
        f.action("alice", &t, "takeover", json!({"reason":"self"}))
            .await,
        409,
        "ownership_conflict",
    );
    let transferred = ok(
        f.action(
            "bob",
            &t,
            "takeover",
            json!({"reason":"Inspected prior workspace"}),
        )
        .await,
        200,
    );
    assert_eq!(transferred["owner_session_id"], "bob");
    assert_eq!(transferred["summary"], "");
    assert!(transferred["blocker"].is_null());
    assert!(transferred["workspace"].is_null());
    assert_eq!(transferred["stale"], false);
    err(
        f.action("alice", &t, "checkpoint", json!({"summary":"old revision"}))
            .await,
        409,
        "revision_conflict",
    );
    err(
        f.action(
            "alice",
            &transferred,
            "complete",
            json!({"summary":"old owner"}),
        )
        .await,
        403,
        "forbidden",
    );
    let events = f.events().await;
    let last = events["items"].as_array().unwrap().last().unwrap();
    assert_eq!(last["kind"], "task.taken_over");
    assert_eq!(last["data"]["previous_owner_session_id"], "alice");
    assert!(last["data"].get("expected_revision").is_none());
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn checkpoint_and_takeover_race_has_one_winner() {
    let f = Fixture::new().await;
    let t = f.create(json!([])).await;
    let t = ok(f.action("alice", &t, "claim", json!({})).await, 200);
    f.stale(&t);
    let (checkpoint, takeover) = tokio::join!(
        f.action("alice", &t, "checkpoint", json!({"summary":"continuing"})),
        f.action("bob", &t, "takeover", json!({"reason":"Inspected state"}))
    );
    assert_eq!(
        [checkpoint.0, takeover.0]
            .iter()
            .filter(|s| **s == 200)
            .count(),
        1
    );
    assert_eq!(
        [checkpoint.0, takeover.0]
            .iter()
            .filter(|s| **s == 409)
            .count(),
        1
    );
    let loser = if checkpoint.0 == 409 {
        checkpoint
    } else {
        takeover
    };
    assert_eq!(loser.1["error"]["code"], "revision_conflict");
}

#[tokio::test]
async fn idempotent_retries_preserve_snapshots_across_takeover_and_restart() {
    let f = Fixture::new().await;
    let t = f.create(json!([])).await;
    let path = format!("/v1/tasks/{}/claim", t["id"].as_str().unwrap());
    let body = json!({"expected_revision":t["revision"]});
    let first = request(
        &f.app,
        "alice",
        "POST",
        &path,
        body.clone(),
        Some("durable"),
    )
    .await;
    assert_eq!(first.0, 200);
    f.stale(&first.1);
    let transferred = ok(
        f.action("bob", &first.1, "takeover", json!({"reason":"inspected"}))
            .await,
        200,
    );
    let restarted = router(f.config.clone(), Store::open(&f.path).unwrap());
    let before = f.events().await;
    assert_eq!(
        request(
            &restarted,
            "alice",
            "POST",
            &path,
            body.clone(),
            Some("durable")
        )
        .await,
        first
    );
    assert_eq!(f.task(&t).await, transferred);
    assert_eq!(f.events().await, before);
    err(
        request(
            &restarted,
            "alice",
            "POST",
            &path,
            json!({"expected_revision":999}),
            Some("durable"),
        )
        .await,
        409,
        "idempotency_conflict",
    );
    let release = format!("/v1/tasks/{}/release", t["id"].as_str().unwrap());
    err(
        request(&restarted, "alice", "POST", &release, body, Some("durable")).await,
        409,
        "idempotency_conflict",
    );
    let task_body = json!({"title":"different actor"});
    assert_eq!(
        request(
            &f.app,
            "bob",
            "POST",
            &format!("/v1/projects/{}/tasks", f.project),
            task_body,
            Some("durable")
        )
        .await
        .0,
        201
    );
}

#[tokio::test]
async fn mappings_are_explicit_normalized_and_machine_bound() {
    let f = Fixture::new().await;
    let path = format!("/v1/projects/{}/mappings", f.project);
    let p = ok(
        post(
            &f.app,
            "alice",
            &path,
            json!({"expected_revision":1,"machine":"alice","checkout_path":"\\tmp\\repo\\.\\"}),
        )
        .await,
        200,
    );
    assert_eq!(
        get(
            &f.app,
            "unregistered",
            "/v1/projects/resolve?machine=alice&path=%2Ftmp%2Frepo"
        )
        .await["id"],
        f.project
    );
    err(
        post(
            &f.app,
            "alice",
            &path,
            json!({"expected_revision":p["revision"],"machine":"bob","checkout_path":"/tmp/other"}),
        )
        .await,
        403,
        "forbidden",
    );
    err(post(&f.app,"alice",&path,json!({"expected_revision":p["revision"],"machine":"alice","checkout_path":"/tmp/../repo"})).await,400,"invalid_request");
    let other = ok(
        post(&f.app, "bob", "/v1/projects", json!({"name":"other"})).await,
        201,
    );
    err(
        post(
            &f.app,
            "alice",
            &format!("/v1/projects/{}/mappings", other["id"].as_str().unwrap()),
            json!({"expected_revision":1,"machine":"alice","checkout_path":"/tmp/repo"}),
        )
        .await,
        409,
        "path_conflict",
    );
    let t = ok(
        post(
            &f.app,
            "bob",
            &format!("/v1/projects/{}/tasks", other["id"].as_str().unwrap()),
            json!({"title":"other","paths":["src"]}),
        )
        .await,
        201,
    );
    ok(f.action("bob", &t, "claim", json!({})).await, 200);
    let t = f.create(json!(["src"])).await;
    ok(f.action("alice", &t, "claim", json!({})).await, 200);
}

#[tokio::test]
async fn event_failure_rolls_back_task_and_response_and_retry_can_succeed() {
    let f = Fixture::new().await;
    let t = f.create(json!(["src"])).await;
    let db = Connection::open(&f.path).unwrap();
    db.execute_batch("CREATE TRIGGER injected BEFORE INSERT ON events WHEN NEW.kind='task.claimed' BEGIN SELECT RAISE(ABORT,'injected'); END").unwrap();
    let path = format!("/v1/tasks/{}/claim", t["id"].as_str().unwrap());
    let body = json!({"expected_revision":t["revision"]});
    err(
        request(&f.app, "alice", "POST", &path, body.clone(), Some("retry")).await,
        500,
        "internal_error",
    );
    assert_eq!(f.task(&t).await, t);
    assert_eq!(
        db.query_row(
            "SELECT COUNT(*) FROM idempotency WHERE key='retry'",
            [],
            |r| r.get::<_, i64>(0)
        )
        .unwrap(),
        0
    );
    db.execute_batch("DROP TRIGGER injected").unwrap();
    assert_eq!(
        request(&f.app, "alice", "POST", &path, body, Some("retry"))
            .await
            .0,
        200
    );
}

#[tokio::test]
async fn defaults_validation_removed_routes_and_identity_permissions() {
    let f = Fixture::new().await;
    err(
        request(&f.app, "unknown", "GET", "/v1/summary", json!({}), None).await,
        401,
        "unauthorized",
    );
    err(
        request(
            &f.app,
            "unregistered",
            "GET",
            "/v1/summary",
            json!({}),
            None,
        )
        .await,
        403,
        "forbidden",
    );
    err(
        post(&f.app, "unregistered", "/v1/projects", json!({"name":"x"})).await,
        403,
        "forbidden",
    );
    err(
        request(
            &f.app,
            "unregistered",
            "GET",
            &format!("/v1/projects/{}/context", f.project),
            json!({}),
            None,
        )
        .await,
        403,
        "forbidden",
    );
    assert_eq!(
        get(&f.app, "unregistered", "/v1/projects").await["items"]
            .as_array()
            .unwrap()
            .len(),
        1
    );
    err(
        post(
            &f.app,
            "alice",
            "/v1/sessions",
            json!({"provider":"claude","machine":"alice"}),
        )
        .await,
        409,
        "invalid_state",
    );
    let t = f.create(json!(["src\\a", "src/a", "src", "."])).await;
    assert_eq!(t["paths"], json!([".", "src", "src/a"]));
    for invalid in ["../src", "/src", "C:relative", "\\\\host\\share", ""] {
        err(
            post(
                &f.app,
                "alice",
                &format!("/v1/projects/{}/tasks", f.project),
                json!({"title":"bad","paths":[invalid]}),
            )
            .await,
            400,
            "invalid_request",
        );
    }
    for field in ["priority", "dependencies", "acceptance_criteria"] {
        let mut body = json!({"title":"bad"});
        body[field] = json!([]);
        err(
            post(
                &f.app,
                "alice",
                &format!("/v1/projects/{}/tasks", f.project),
                body,
            )
            .await,
            400,
            "invalid_request",
        );
    }
    err(
        f.action("alice", &t, "checkpoint", json!({"summary":" "}))
            .await,
        400,
        "invalid_request",
    );
    for action in [
        "renew",
        "block",
        "review/claim",
        "submit",
        "integrate",
        "recover",
    ] {
        err(
            request(
                &f.app,
                "alice",
                "POST",
                &format!("/v1/tasks/{}/{action}", t["id"].as_str().unwrap()),
                json!({}),
                None,
            )
            .await,
            404,
            "not_found",
        );
    }
    err(
        request(
            &f.app,
            "alice",
            "GET",
            &format!("/v1/projects/{}/tasks?status=ready", f.project),
            json!({}),
            None,
        )
        .await,
        400,
        "invalid_request",
    );
}

#[test]
fn schema_versions_config_and_stale_boundary() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("old.sqlite");
    let db = Connection::open(&path).unwrap();
    db.execute_batch("CREATE TABLE sentinel(value TEXT); INSERT INTO sentinel VALUES('preserved'); PRAGMA user_version=1").unwrap();
    drop(db);
    let before = std::fs::read(&path).unwrap();
    assert!(Store::open(&path).is_err());
    assert_eq!(std::fs::read(&path).unwrap(), before);
    assert!(Store::init(&path).is_err());
    assert_eq!(std::fs::read(&path).unwrap(), before);
    let mut c = config(dir.path().join("new.sqlite"));
    assert!(c.validate().is_ok());
    c.listen = "0.0.0.0:8790".parse().unwrap();
    assert!(c.validate().is_err());
    let token = format!(
        "name='x'\nsha256='{}'\nmachine='x'\ncoordinator=true",
        "a".repeat(64)
    );
    assert!(toml::from_str::<Token>(&token).is_err());
    let mut task = json!({"status":"working","owner_last_seen_at":crate::model::stamp(1000)});
    crate::model::prepare_task(&mut task, 2799).unwrap();
    assert_eq!(task["stale"], false);
    crate::model::prepare_task(&mut task, 2800).unwrap();
    assert_eq!(task["stale"], true);
    task["stale_after_seconds"] = json!(7200);
    crate::model::prepare_task(&mut task, 8199).unwrap();
    assert_eq!(task["stale"], false);
    crate::model::prepare_task(&mut task, 8200).unwrap();
    assert_eq!(task["stale"], true);
    task["status"] = json!("done");
    crate::model::prepare_task(&mut task, 10000).unwrap();
    assert_eq!(task["stale"], false);
}

#[tokio::test]
async fn custom_stale_window_is_persisted_owner_controlled_and_used_for_takeover() {
    let f = Fixture::new().await;
    let t = ok(
        post(
            &f.app,
            "alice",
            &format!("/v1/projects/{}/tasks", f.project),
            json!({"title":"Watch merges", "stale_after_seconds":7200}),
        )
        .await,
        201,
    );
    assert_eq!(t["resources"], json!([]));
    let t = ok(f.action("alice", &t, "claim", json!({})).await, 200);
    let seen = crate::model::stamp(crate::model::now() - 3600);
    Connection::open(&f.path)
        .unwrap()
        .execute(
            "UPDATE tasks SET body=json_set(body,'$.owner_last_seen_at',?1) WHERE id=?2",
            [&seen, t["id"].as_str().unwrap()],
        )
        .unwrap();
    assert_eq!(f.task(&t).await["stale"], false);
    err(
        f.action("bob", &t, "takeover", json!({"reason":"Continue"}))
            .await,
        409,
        "not_stale",
    );
    err(
        f.action(
            "bob",
            &t,
            "checkpoint",
            json!({"summary":"Change", "stale_after_seconds":1}),
        )
        .await,
        403,
        "forbidden",
    );
    let t = ok(
        f.action(
            "alice",
            &t,
            "checkpoint",
            json!({"summary":"Still watching", "stale_after_seconds":10800}),
        )
        .await,
        200,
    );
    let restarted = router(f.config.clone(), Store::open(&f.path).unwrap());
    assert_eq!(
        get(
            &restarted,
            "alice",
            &format!("/v1/tasks/{}", t["id"].as_str().unwrap())
        )
        .await["stale_after_seconds"],
        10800
    );
    let t = ok(
        f.action("alice", &t, "release", json!({"reason":"Handoff"}))
            .await,
        200,
    );
    assert_eq!(t["stale_after_seconds"], 10800);
    let t = ok(
        f.action("bob", &t, "claim", json!({"stale_after_seconds":3600}))
            .await,
        200,
    );
    assert_eq!(t["stale_after_seconds"], 3600);
    for invalid in [
        json!(null),
        json!(0),
        json!(-1),
        json!(true),
        json!(1.5),
        json!("7200"),
        json!([]),
        json!(u64::MAX),
    ] {
        err(
            post(
                &f.app,
                "alice",
                &format!("/v1/projects/{}/tasks", f.project),
                json!({"title":"Invalid window", "stale_after_seconds":invalid}),
            )
            .await,
            400,
            "invalid_request",
        );
        err(
            f.action(
                "bob",
                &t,
                "checkpoint",
                json!({"summary":"Invalid window", "stale_after_seconds":invalid}),
            )
            .await,
            400,
            "invalid_request",
        );
    }
    assert_eq!(f.task(&t).await, t);
}

#[tokio::test]
async fn named_resources_are_atomic_exact_project_scoped_and_follow_ownership() {
    let f = Fixture::new().await;
    let route = format!("/v1/projects/{}/tasks", f.project);
    let a = ok(
        post(
            &f.app,
            "alice",
            &route,
            json!({"title":"Board", "resources":["board:imx95", "board:imx95"]}),
        )
        .await,
        201,
    );
    let b = ok(
        post(
            &f.app,
            "bob",
            &route,
            json!({"title":"Same board", "resources":["board:imx95"]}),
        )
        .await,
        201,
    );
    assert_eq!(a["paths"], json!([]));
    assert_eq!(a["resources"], json!(["board:imx95"]));
    let (ra, rb) = tokio::join!(
        f.action("alice", &a, "claim", json!({})),
        f.action("bob", &b, "claim", json!({}))
    );
    assert_eq!([ra.0, rb.0].into_iter().filter(|s| *s == 200).count(), 1);
    let (held, waiting, actor) = if ra.0 == 200 {
        (ra.1, b, "alice")
    } else {
        (rb.1, a, "bob")
    };
    let owner = held["owner_session_id"].clone();
    f.stale(&held);
    let conflict = f.action("carol", &waiting, "claim", json!({})).await;
    assert_eq!(conflict.1["error"]["details"]["resource"], "board:imx95");
    assert_eq!(conflict.1["error"]["details"]["owner_session_id"], owner);
    let hint = conflict.1["error"]["message"].as_str().unwrap();
    for part in [actor, "board:imx95", "disjoint", "--resources"] {
        assert!(hint.contains(part), "{hint}");
    }
    err(conflict, 409, "resource_conflict");
    assert_eq!(f.task(&waiting).await["status"], "open");
    let held = ok(
        f.action(
            "carol",
            &held,
            "takeover",
            json!({"reason":"Inspected board"}),
        )
        .await,
        200,
    );
    err(
        f.action(actor, &waiting, "claim", json!({})).await,
        409,
        "resource_conflict",
    );
    let _released = ok(
        f.action("carol", &held, "release", json!({"reason":"Board free"}))
            .await,
        200,
    );
    let waiting = ok(f.action(actor, &waiting, "claim", json!({})).await, 200);
    ok(
        f.action(
            actor,
            &waiting,
            "complete",
            json!({"summary":"Deployment finished"}),
        )
        .await,
        200,
    );
    ok(f.action("alice", &_released, "claim", json!({})).await, 200);
    // Resource names have exact equality, independent of filesystem paths.
    let distinct = ok(post(&f.app, "alice", &route, json!({"title":"Distinct", "paths":["."], "resources":["board:imx95/other", "board:IMX95"]})).await, 201);
    ok(f.action("bob", &distinct, "claim", json!({})).await, 200);
    let p = ok(
        post(&f.app, "alice", "/v1/projects", json!({"name":"Other"})).await,
        201,
    );
    let other = ok(
        post(
            &f.app,
            "alice",
            &format!("/v1/projects/{}/tasks", p["id"].as_str().unwrap()),
            json!({"title":"Other board", "resources":["board:imx95"]}),
        )
        .await,
        201,
    );
    ok(f.action("bob", &other, "claim", json!({})).await, 200);
    for invalid in [
        json!(null),
        json!("board:imx95"),
        json!([""]),
        json!([" board:x"]),
        json!(["board:x\n"]),
        json!([1]),
        json!(["\u{0000}"]),
    ] {
        err(
            post(
                &f.app,
                "alice",
                &route,
                json!({"title":"Bad", "resources":invalid}),
            )
            .await,
            400,
            "invalid_request",
        );
    }
}

#[tokio::test]
async fn legacy_tasks_default_without_mutating_reads_and_mapping_errors_are_actionable() {
    let f = Fixture::new().await;
    let t = f.create(json!([])).await;
    Connection::open(&f.path).unwrap().execute(
        "UPDATE tasks SET body=json_remove(body,'$.resources','$.stale_after_seconds') WHERE id=?1",
        [t["id"].as_str().unwrap()]).unwrap();
    let before = f.stored(&t);
    let events = f.events().await;
    assert_eq!(f.task(&t).await, t);
    assert_eq!(f.stored(&t), before);
    assert_eq!(f.events().await, events);
    let t = ok(f.action("alice", &t, "claim", json!({})).await, 200);
    assert_eq!(t["resources"], json!([]));
    assert_eq!(t["stale_after_seconds"], 1800);
    let (status, error) = request(
        &f.app,
        "alice",
        "GET",
        "/v1/projects/resolve?machine=alice&path=/unmapped",
        json!({}),
        None,
    )
    .await;
    assert_eq!(status, 404);
    assert_eq!(error["error"]["code"], "not_found");
    let hint = error["error"]["message"].as_str().unwrap();
    for part in ["project list", "project map", "--project"] {
        assert!(hint.contains(part), "{hint}");
    }
    assert_eq!(error["error"]["details"]["path"], "/unmapped");
}

#[tokio::test]
async fn clearing_blocker_preserves_event_input_and_legacy_retry_snapshot() {
    let f = Fixture::new().await;
    let task = f.create(json!([])).await;
    let task = ok(f.action("alice", &task, "claim", json!({})).await, 200);
    let path = format!("/v1/tasks/{}/checkpoint", task["id"].as_str().unwrap());
    let body =
        json!({"expected_revision":task["revision"],"summary":"Continuing","blocker":"\u{3000}"});
    let key = Some("clear-blocker");
    let result = ok(
        request(&f.app, "alice", "POST", &path, body.clone(), key).await,
        200,
    );
    assert_eq!(result["blocker"], Value::Null);
    let events = f.events().await;
    let last = events["items"].as_array().unwrap().last().unwrap();
    assert_eq!(last["data"]["blocker"], body["blocker"]);

    // A pre-fix checkpoint would have cached the blank string it originally returned.
    let db = Connection::open(&f.path).unwrap();
    db.execute("UPDATE idempotency SET response=json_set(response,'$.blocker',?1) WHERE session_id='alice' AND key='clear-blocker'", [body["blocker"].as_str().unwrap()]).unwrap();
    let replay = ok(
        request(&f.app, "alice", "POST", &path, body.clone(), key).await,
        200,
    );
    assert_eq!(replay["blocker"], body["blocker"]);
    assert_eq!(f.task(&task).await, result);
    assert_eq!(f.events().await, events);
}

#[test]
fn feedback_migration_preserves_legacy_objects_and_is_explicit() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("schema2.sqlite");
    let db = Connection::open(&path).unwrap();
    db.execute_batch(include_str!("schema.sql")).unwrap();
    db.execute_batch("INSERT INTO sessions VALUES('s','{\"id\":\"s\",\"machine\":\"m\"}');
        INSERT INTO projects VALUES('p','{\"id\":\"p\"}');
        INSERT INTO tasks VALUES('t','p','{\"id\":\"t\",\"project_id\":\"p\"}');
        INSERT INTO mappings VALUES('m','/work','p','s');
        INSERT INTO events VALUES(42,'p','t','s','task.created','{\"task_id\":\"t\"}','2020-01-01T00:00:00Z');
        INSERT INTO idempotency VALUES('s','key','POST','/v1/projects','{}',201,'{\"id\":\"p\"}');").unwrap();
    let snapshot = |db: &Connection| -> Vec<Vec<Vec<Value>>> {
        [
            "sessions",
            "projects",
            "tasks",
            "mappings",
            "events",
            "idempotency",
        ]
        .into_iter()
        .map(|table| {
            let mut statement = db.prepare(&format!("SELECT * FROM {table}")).unwrap();
            let columns = statement.column_count();
            statement
                .query_map([], |r| {
                    Ok((0..columns)
                        .map(|i| match r.get_ref(i).unwrap() {
                            rusqlite::types::ValueRef::Null => Value::Null,
                            rusqlite::types::ValueRef::Integer(n) => json!(n),
                            rusqlite::types::ValueRef::Text(s) => {
                                json!(std::str::from_utf8(s).unwrap())
                            }
                            _ => panic!("unexpected fixture value"),
                        })
                        .collect())
                })
                .unwrap()
                .collect::<rusqlite::Result<Vec<_>>>()
                .unwrap()
        })
        .collect()
    };
    let original = snapshot(&db);
    drop(db);
    let bytes = std::fs::read(&path).unwrap();
    let error = Store::open(&path).err().unwrap().to_string();
    assert!(error.contains("explicit migration"), "{error}");
    assert_eq!(std::fs::read(&path).unwrap(), bytes);
    assert!(Store::migrate(&path).unwrap());
    let db = Connection::open(&path).unwrap();
    assert_eq!(snapshot(&db), original);
    assert_eq!(
        db.pragma_query_value(None, "user_version", |r| r.get::<_, i64>(0))
            .unwrap(),
        3
    );
    assert_eq!(
        db.query_row("SELECT COUNT(*) FROM feedback", [], |r| r.get::<_, i64>(0))
            .unwrap(),
        0
    );
    assert_eq!(
        db.query_row(
            "SELECT seq FROM sqlite_sequence WHERE name='events'",
            [],
            |r| r.get::<_, i64>(0)
        )
        .unwrap(),
        42
    );
    drop(db);
    Store::open(&path).unwrap();
    let bytes = std::fs::read(&path).unwrap();
    assert!(!Store::migrate(&path).unwrap());
    assert_eq!(std::fs::read(&path).unwrap(), bytes);
    let missing = dir.path().join("missing.sqlite");
    assert!(Store::migrate(&missing).is_err());
    assert!(!missing.exists());
}

#[test]
fn feedback_migration_failure_rolls_back_all_schema_changes() {
    let dir = tempfile::tempdir().unwrap();
    for version in [0, 1, 2, 4] {
        let path = dir.path().join(format!("bad-{version}.sqlite"));
        let db = Connection::open(&path).unwrap();
        db.execute_batch(include_str!("schema.sql")).unwrap();
        // A collision occurs halfway through migration, after feedback itself is created.
        db.execute_batch("CREATE TABLE feedback_comments(sentinel TEXT); INSERT INTO feedback_comments VALUES('preserve');").unwrap();
        db.pragma_update(None, "user_version", version).unwrap();
        drop(db);
        let bytes = std::fs::read(&path).unwrap();
        assert!(Store::migrate(&path).is_err());
        assert_eq!(
            std::fs::read(&path).unwrap(),
            bytes,
            "failed migration changed schema {version}"
        );
        let db = Connection::open(&path).unwrap();
        assert_eq!(
            db.query_row(
                "SELECT COUNT(*) FROM sqlite_master WHERE name='feedback'",
                [],
                |r| r.get::<_, i64>(0)
            )
            .unwrap(),
            0
        );
    }
}

#[tokio::test]
async fn feedback_children_replay_and_transaction_failure_are_atomic() {
    let f = Fixture::new().await;
    let created = ok(
        post(
            &f.app,
            "alice",
            "/v1/feedback",
            json!({"title":"Cursor problem","description":"Reproduction"}),
        )
        .await,
        201,
    );
    let base = format!("/v1/feedback/{}", created["id"].as_str().unwrap());
    let vote = ok(
        post(&f.app, "bob", &format!("{base}/vote"), json!({})).await,
        200,
    );
    let repeat = ok(
        post(&f.app, "bob", &format!("{base}/vote"), json!({})).await,
        200,
    );
    assert_eq!(vote, repeat);
    let comment_body = json!({"text":"Minimal repro includes 100%_literal"});
    let comment = request(
        &f.app,
        "carol",
        "POST",
        &format!("{base}/comments"),
        comment_body.clone(),
        Some("comment-key"),
    )
    .await;
    assert_eq!(comment.0, 201);
    assert_eq!(
        request(
            &f.app,
            "carol",
            "POST",
            &format!("{base}/comments"),
            comment_body,
            Some("comment-key")
        )
        .await,
        comment
    );
    let value = get(&f.app, "alice", &base).await;
    assert_eq!(value["revision"], 1);
    assert_eq!(value["updated_at"], created["updated_at"]);
    assert_eq!(value["support_count"], 1);
    assert_eq!(value["comment_count"], 1);
    let events = get(&f.app, "alice", &format!("{base}/events")).await;
    assert_eq!(events["items"].as_array().unwrap().len(), 3);
    assert!(
        events["items"]
            .as_array()
            .unwrap()
            .iter()
            .all(|e| e["project_id"].is_null() && e["task_id"].is_null())
    );
    let db = Connection::open(&f.path).unwrap();
    db.execute_batch("CREATE TRIGGER fail_feedback_event BEFORE INSERT ON events WHEN NEW.kind LIKE 'feedback.%' BEGIN SELECT RAISE(ABORT,'forced failure'); END;").unwrap();
    for (action, body) in [
        ("comments", json!({"text":"must roll back"})),
        ("vote", json!({})),
        (
            "update",
            json!({"expected_revision":1,"status":"accepted","reason":"must roll back"}),
        ),
    ] {
        err(
            post(&f.app, "alice", &format!("{base}/{action}"), body).await,
            500,
            "internal_error",
        );
    }
    err(
        post(
            &f.app,
            "alice",
            "/v1/feedback",
            json!({"title":"Must roll back","description":"detail"}),
        )
        .await,
        500,
        "internal_error",
    );
    assert_eq!(get(&f.app, "alice", &base).await, value);
    assert_eq!(
        get(&f.app, "alice", "/v1/feedback").await["items"]
            .as_array()
            .unwrap()
            .len(),
        1
    );
    assert!(
        db.execute("UPDATE feedback_comments SET text='edit'", [])
            .is_err()
    );
    assert!(db.execute("DELETE FROM feedback_votes", []).is_err());
    db.execute_batch("DROP TRIGGER fail_feedback_event")
        .unwrap();
    ok(
        post(&f.app, "alice", &format!("{base}/vote"), json!({})).await,
        200,
    );
    assert_eq!(get(&f.app, "alice", &base).await["support_count"], 2);
}

#[tokio::test]
async fn feedback_metadata_cas_does_not_conflict_with_concurrent_children() {
    let f = Fixture::new().await;
    let created = ok(
        post(
            &f.app,
            "alice",
            "/v1/feedback",
            json!({"title":"Concurrent feedback","description":"Reproduction"}),
        )
        .await,
        201,
    );
    let base = format!("/v1/feedback/{}", created["id"].as_str().unwrap());
    let comment_path = format!("{base}/comments");
    let update_path = format!("{base}/update");
    let vote_path = format!("{base}/vote");
    let (comment, update, vote1, vote2) = tokio::join!(
        post(&f.app, "bob", &comment_path, json!({"text":"New evidence"})),
        post(
            &f.app,
            "alice",
            &update_path,
            json!({"expected_revision":1,"status":"accepted","reason":"Reproduced"})
        ),
        post(&f.app, "carol", &vote_path, json!({})),
        post(&f.app, "carol", &vote_path, json!({}))
    );
    ok(comment, 201);
    ok(update, 200);
    assert_eq!(ok(vote1, 200), ok(vote2, 200));
    let current = get(&f.app, "bob", &base).await;
    assert_eq!(current["revision"], 2);
    assert_eq!(current["comment_count"], 1);
    assert_eq!(current["support_count"], 1);
    let (left, right) = tokio::join!(
        post(
            &f.app,
            "alice",
            &update_path,
            json!({"expected_revision":2,"status":"declined","reason":"Not useful"})
        ),
        post(
            &f.app,
            "bob",
            &update_path,
            json!({"expected_revision":2,"status":"open","reason":"Needs evidence"})
        )
    );
    let statuses = [left.0, right.0];
    assert!(
        statuses.contains(&200) && statuses.contains(&409),
        "{left:?} {right:?}"
    );
    assert_eq!(get(&f.app, "alice", &base).await["revision"], 3);
}

async fn update_get(
    app: &Router,
    path: &str,
    headers: &[(&str, &str)],
    body: &str,
) -> (u16, Value) {
    let mut request = Request::builder().method("GET").uri(path);
    for (name, value) in headers {
        request = request.header(*name, *value);
    }
    let response = app
        .clone()
        .oneshot(request.body(Body::from(body.to_owned())).unwrap())
        .await
        .unwrap();
    let status = response.status().as_u16();
    let bytes = to_bytes(response.into_body(), client_release::MAX_BYTES + 1)
        .await
        .unwrap();
    (status, serde_json::from_slice(&bytes).unwrap())
}

#[tokio::test]
async fn release_endpoints_require_machine_auth_without_a_chat_and_reject_inputs() {
    let f = Fixture::new().await;
    for path in ["/v1/client-release", "/v1/client-release/offer"] {
        err(update_get(&f.app, path, &[], "").await, 401, "unauthorized");
        err(
            update_get(&f.app, path, &[("authorization", "Bearer incorrect")], "").await,
            401,
            "unauthorized",
        );
        let headers = [("authorization", "Bearer unregistered")];
        let value = ok(update_get(&f.app, path, &headers, "").await, 200);
        assert_eq!(value["protocol"], 2);
        assert_eq!(
            value["release"],
            client_release::bundle().unwrap()["release"]
        );
        err(
            update_get(&f.app, &format!("{path}?path=/etc/passwd"), &headers, "").await,
            400,
            "invalid_request",
        );
        err(
            update_get(&f.app, path, &headers, "{}").await,
            400,
            "invalid_request",
        );
        err(
            post(&f.app, "alice", path, json!({})).await,
            404,
            "not_found",
        );
    }
    let headers = [("authorization", "Bearer alice")];
    let package = ok(
        update_get(&f.app, "/v1/client-release", &headers, "").await,
        200,
    );
    let offer = ok(
        update_get(&f.app, "/v1/client-release/offer", &headers, "").await,
        200,
    );
    assert_eq!(package, *client_release::bundle().unwrap());
    assert!(offer.get("files").is_none());
    assert_eq!(offer.as_object().unwrap().len(), 6);
    assert_eq!(offer["components"], json!(["client", "updater", "skill"]));
    assert_eq!(offer["approval_required"], true);
    assert!(serde_json::to_vec(&offer).unwrap().len() < 1024);
}

#[tokio::test]
async fn update_notices_preserve_normal_reads_authentication_and_database_state() {
    let f = Fixture::new().await;
    let task = f.create(json!(["src"])).await;
    let db = Connection::open(&f.path).unwrap();
    let before: (i64, i64) = (
        db.query_row("SELECT COUNT(*) FROM events", [], |r| r.get(0))
            .unwrap(),
        db.query_row("SELECT COUNT(*) FROM idempotency", [], |r| r.get(0))
            .unwrap(),
    );
    let release = client_release::bundle().unwrap()["release"]
        .as_str()
        .unwrap();
    let health = ok(
        update_get(
            &f.app,
            "/v1/health",
            &[("authorization", "Bearer alice")],
            "",
        )
        .await,
        200,
    );
    assert_eq!(health["status"], "ok");
    assert_eq!(health["api_version"], 1);
    assert_eq!(health["client_update"]["available"], true);
    assert!(health["client_update"].get("files").is_none());
    for path in [
        "/v1/summary".to_owned(),
        format!("/v1/projects/{}/context", f.project),
        format!("/v1/projects/{}/status", f.project),
    ] {
        err(
            update_get(&f.app, &path, &[("authorization", "Bearer alice")], "").await,
            400,
            "invalid_request",
        );
        err(
            update_get(
                &f.app,
                &path,
                &[
                    ("authorization", "Bearer alice"),
                    ("x-agent-session", "bob"),
                ],
                "",
            )
            .await,
            403,
            "forbidden",
        );
        let mut current = ok(
            update_get(
                &f.app,
                &path,
                &[
                    ("authorization", "Bearer alice"),
                    ("x-agent-session", "alice"),
                    ("x-agent-work-client-release", release),
                ],
                "",
            )
            .await,
            200,
        );
        let mut outdated = get(&f.app, "alice", &path).await;
        assert_eq!(current["client_update"]["available"], false);
        assert_eq!(outdated["client_update"]["available"], true);
        current.as_object_mut().unwrap().remove("client_update");
        outdated.as_object_mut().unwrap().remove("client_update");
        assert_eq!(current, outdated);
    }
    assert_eq!(f.task(&task).await, task);
    let after: (i64, i64) = (
        db.query_row("SELECT COUNT(*) FROM events", [], |r| r.get(0))
            .unwrap(),
        db.query_row("SELECT COUNT(*) FROM idempotency", [], |r| r.get(0))
            .unwrap(),
    );
    assert_eq!(
        before, after,
        "Reads must not record delivery or prompt acknowledgement"
    );
}

#[tokio::test]
async fn offer_reminder_headers_are_bound_to_the_current_release() {
    let f = Fixture::new().await;
    let release = client_release::bundle().unwrap()["release"]
        .as_str()
        .unwrap();
    let until = (chrono::Utc::now().timestamp() + 3600).to_string();
    let headers = [
        ("authorization", "Bearer alice"),
        ("x-agent-work-deferred-release", release),
        ("x-agent-work-defer-until", until.as_str()),
    ];
    let deferred = ok(
        update_get(&f.app, "/v1/client-release/offer", &headers, "").await,
        200,
    );
    assert_eq!(deferred["available"], true);
    assert_eq!(deferred["deferred"], true);
    assert_eq!(deferred["approval_required"], true);
    let package = ok(
        update_get(&f.app, "/v1/client-release", &headers, "").await,
        200,
    );
    assert_eq!(package, *client_release::bundle().unwrap());
    let mut changed = headers;
    changed[1].1 = "previous-release";
    let value = ok(
        update_get(&f.app, "/v1/client-release/offer", &changed, "").await,
        200,
    );
    assert_eq!(value["deferred"], false);
}

#[tokio::test]
async fn server_mode_headers_never_exempt_client_release_consent() {
    let f = Fixture::new().await;
    let current = client_release::bundle().unwrap()["release"]
        .as_str()
        .unwrap();
    let outdated = "0".repeat(64);
    for installed in [outdated.as_str(), current] {
        for path in ["/v1/health", "/v1/client-release/offer", "/v1/summary"] {
            let value = ok(
                update_get(
                    &f.app,
                    path,
                    &[
                        ("authorization", "Bearer alice"),
                        ("x-agent-session", "alice"),
                        ("x-agent-work-update-mode", "server"),
                        ("x-agent-work-server-host", "true"),
                        ("x-agent-memory-update-mode", "server"),
                        ("x-agent-work-client-release", installed),
                    ],
                    "",
                )
                .await,
                200,
            );
            let offer = if path.ends_with("/offer") {
                &value
            } else {
                &value["client_update"]
            };
            assert_eq!(offer["release"], current);
            assert_eq!(offer["available"], installed != current);
            assert_eq!(offer["approval_required"], true);
        }
    }
}

#[tokio::test]
async fn active_context_preserves_holds_history_and_read_semantics() {
    let f = Fixture::new().await;
    let open = f.create(json!([])).await;
    let work = f.create(json!(["src"])).await;
    let work = ok(f.action("bob", &work, "claim", json!({})).await, 200);
    f.stale(&work);
    let done = f.create(json!([])).await;
    let done = ok(f.action("carol", &done, "claim", json!({})).await, 200);
    let done = ok(
        f.action("carol", &done, "complete", json!({"summary":"done"}))
            .await,
        200,
    );
    let cancelled = f.create(json!([])).await;
    ok(
        f.action("alice", &cancelled, "cancel", json!({"reason":"unused"}))
            .await,
        200,
    );
    let before = f.stored(&work);
    let events = f.events().await;
    let route = format!("/v1/projects/{}/context", f.project);
    let full = get(&f.app, "alice", &route).await;
    assert!(full.get("view").is_none());
    assert_eq!(full["tasks"].as_array().unwrap().len(), 4);
    for suffix in ["context", "status"] {
        let active = get(
            &f.app,
            "alice",
            &format!("/v1/projects/{}/{suffix}?view=active", f.project),
        )
        .await;
        assert_eq!(active["view"], "active");
        let expected: Vec<_> = full["tasks"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|t| t["status"] == "open" || t["status"] == "working")
            .cloned()
            .collect();
        assert_eq!(active["tasks"], json!(expected));
        assert_eq!(active["latest_event_id"], full["latest_event_id"]);
        assert_eq!(
            active["sessions"]
                .as_array()
                .unwrap()
                .iter()
                .map(|s| s["id"].as_str().unwrap())
                .collect::<Vec<_>>(),
            vec!["alice", "bob"]
        );
        assert!(
            active["tasks"]
                .as_array()
                .unwrap()
                .iter()
                .any(|t| t["id"] == work["id"] && t["stale"] == true)
        );
    }
    assert_eq!(f.stored(&work), before);
    assert_eq!(f.events().await, events);
    assert_eq!(
        get(&f.app, "alice", &(route.clone() + "?view=all")).await,
        full
    );
    err(
        request(
            &f.app,
            "alice",
            "GET",
            &(route + "?view=typo"),
            json!({}),
            None,
        )
        .await,
        400,
        "invalid_request",
    );
    // A stale holder omitted from terminal history remains authoritative.
    err(
        f.action("alice", &open, "claim", json!({"paths":["src/child"]}))
            .await,
        409,
        "path_conflict",
    );
    assert_eq!(f.task(&done).await["status"], "done");
}
