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

const OID: &str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
struct Fixture {
    _dir: TempDir,
    path: PathBuf,
    app: Router,
    config: Config,
    project: String,
}
fn config(path: PathBuf) -> Config {
    Config {
        listen: "127.0.0.1:8790".parse().unwrap(),
        database: path,
        tokens: [
            ("coord", true),
            ("author", false),
            ("reviewer", false),
            ("other", true),
        ]
        .into_iter()
        .map(|(s, c)| Token {
            name: s.into(),
            sha256: format!("{:x}", Sha256::digest(s.as_bytes())),
            session_id: s.into(),
            coordinator: c,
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
    let mut builder = Request::builder()
        .method(method)
        .uri(path)
        .header("authorization", format!("Bearer {actor}"))
        .header("content-type", "application/json");
    if let Some(k) = key {
        builder = builder.header("idempotency-key", k);
    }
    let resp = app
        .clone()
        .oneshot(
            builder
                .body(Body::from(serde_json::to_vec(&body).unwrap()))
                .unwrap(),
        )
        .await
        .unwrap();
    let status = resp.status().as_u16();
    let bytes = to_bytes(resp.into_body(), usize::MAX).await.unwrap();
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
impl Fixture {
    async fn new() -> Self {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("work.sqlite");
        Store::init(&path).unwrap();
        let config = config(path.clone());
        let app = router(config.clone(), Store::open(&path).unwrap());
        for s in ["coord", "author", "reviewer", "other"] {
            let (status, value) = post(
                &app,
                s,
                "/v1/sessions",
                json!({"provider":"codex","machine":s}),
            )
            .await;
            assert_eq!(status, 201, "{value}");
        }
        let (s, p) = post(&app, "coord", "/v1/projects", json!({"name":"test"})).await;
        assert_eq!(s, 201, "{p}");
        Self {
            _dir: dir,
            path,
            app,
            config,
            project: p["id"].as_str().unwrap().into(),
        }
    }
    async fn plan(&self, tasks: Value, approve: bool) -> Value {
        let (s,p)=post(&self.app,"author",&format!("/v1/projects/{}/plans",self.project),json!({"title":"plan","scope":"bounded","acceptance_criteria":["passes"],"tasks":tasks})).await;
        assert_eq!(s, 201, "{p}");
        if approve {
            let (s, p) = post(
                &self.app,
                "coord",
                &format!("/v1/plans/{}/approve", p["id"].as_str().unwrap()),
                json!({"expected_revision":1,"message_ref":"chat:approval"}),
            )
            .await;
            assert_eq!(s, 200, "{p}");
            p
        } else {
            p
        }
    }
    async fn task(&self, id: &str) -> Value {
        get(&self.app, "author", &format!("/v1/tasks/{id}")).await
    }
    async fn claim(&self, id: &str, actor: &str) -> (u16, Value) {
        let t = self.task(id).await;
        post(
            &self.app,
            actor,
            &format!("/v1/tasks/{id}/claim"),
            json!({"expected_revision":t["revision"],"workspace":work(actor,id)}),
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
    fn expire(&self, task: &str) {
        Connection::open(&self.path)
            .unwrap()
            .execute(
                "UPDATE leases SET expires_at='2000-01-01T00:00:00Z' WHERE task_id=?1",
                [task],
            )
            .unwrap();
    }
}
fn task(key: &str, resource: &str) -> Value {
    json!({"key":key,"title":key,"purpose":"test","acceptance_criteria":["passes"],"declared_scope":resource,"resources":[{"kind":"path","value":resource,"mode":"file"}]})
}
fn work(actor: &str, id: &str) -> Value {
    json!({"machine":actor,"path":format!("/tmp/{actor}/{id}"),"branch":"work","base_commit":OID,"current_commit":OID})
}
fn code(v: &Value) -> &str {
    v["error"]["code"].as_str().unwrap()
}

#[tokio::test]
async fn independent_review_serial_integration_and_completion() {
    let f = Fixture::new().await;
    let p = f
        .plan(json!([task("one", "src/a"), task("two", "src/b")]), true)
        .await;
    let mut reviewed = vec![];
    for id in p["task_ids"].as_array().unwrap() {
        let id = id.as_str().unwrap();
        let (s, t) = f.claim(id, "author").await;
        assert_eq!(s, 200, "{t}");
        let (s, t) = f
            .action(
                "author",
                &t,
                "submit",
                json!({"lease_id":t["lease"]["id"],"commit":OID,"evidence":["tests"]}),
            )
            .await;
        assert_eq!(s, 200, "{t}");
        let (s, e) = f
            .action("author", &t, "review/claim", json!({"commit":OID}))
            .await;
        assert_eq!(s, 403, "{e}");
        let (s, t) = f
            .action("reviewer", &t, "review/claim", json!({"commit":OID}))
            .await;
        assert_eq!(s, 200, "{t}");
        assert_eq!(t["owner_session_id"], "author");
        assert_eq!(t["lease"]["session_id"], "reviewer");
        let (s,t)=f.action("reviewer",&t,"review/decide",json!({"lease_id":t["lease"]["id"],"commit":OID,"decision":"approved","summary":"checked","evidence":["review"]})).await;
        assert_eq!(s, 200, "{t}");
        reviewed.push(t);
    }
    let b = json!({"commit":OID,"validation_evidence":["checks"],"authorization_ref":"project:authorized"});
    let (s, e) = f
        .action("other", &reviewed[0], "integrate", b.clone())
        .await;
    assert_eq!(s, 403, "{e}");
    let (s, integrating) = f
        .action("coord", &reviewed[0], "integrate", b.clone())
        .await;
    assert_eq!(s, 200, "{integrating}");
    let (s, e) = f.action("coord", &reviewed[1], "integrate", b).await;
    assert_eq!(s, 409, "{e}");
    assert_eq!(code(&e), "integration_busy");
    let (s,done)=f.action("coord",&integrating,"complete",json!({"lease_id":integrating["lease"]["id"],"reviewed_commit":OID,"resulting_commit":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","evidence":["merged and accepted"]})).await;
    assert_eq!(s, 200, "{done}");
    assert_eq!(done["stage"], "done");
    let status = get(
        &f.app,
        "author",
        &format!("/v1/projects/{}/status", f.project),
    )
    .await;
    assert!(status["integration"].is_null());
    assert_eq!(done["owner_session_id"], "author");
    let (s, e) = f
        .action("author", &done, "renew", json!({"lease_id":"old"}))
        .await;
    assert_eq!(s, 409, "{e}");
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn atomic_claims_overlap_and_disjoint_work() {
    let f = Fixture::new().await;
    let p = f
        .plan(
            json!([
                task("a", "src/a"),
                task("b", "src/a/sub"),
                task("c", "src2/a")
            ]),
            true,
        )
        .await;
    let ids = p["task_ids"].as_array().unwrap();
    let a = ids[0].as_str().unwrap();
    let t = f.task(a).await;
    // Independent Store instances/SQLite connections emulate separate service handles.
    let app2 = router(f.config.clone(), Store::open(&f.path).unwrap());
    let body = json!({"expected_revision":t["revision"],"workspace":work("author",a)});
    let body2 = json!({"expected_revision":t["revision"],"workspace":work("reviewer",a)});
    let path = format!("/v1/tasks/{a}/claim");
    let (first, second) = tokio::join!(
        post(&f.app, "author", &path, body),
        post(&app2, "reviewer", &path, body2)
    );
    assert_eq!([first.0, second.0].iter().filter(|s| **s == 200).count(), 1);
    let (s, e) = f.claim(ids[1].as_str().unwrap(), "other").await;
    assert_eq!(s, 409, "{e}");
    assert_eq!(code(&e), "resource_conflict");
    assert_eq!(e["error"]["details"]["task_id"], a);
    let (s, t) = f.claim(ids[2].as_str().unwrap(), "other").await;
    assert_eq!(s, 200, "{t}");
    let db = Connection::open(&f.path).unwrap();
    let count: i64 = db
        .query_row("SELECT COUNT(*) FROM reservations", [], |r| r.get(0))
        .unwrap();
    assert_eq!(count, 2);
}

#[tokio::test]
async fn expiry_is_durable_on_failure_and_transfer_fences_old_owner() {
    let f = Fixture::new().await;
    let p = f
        .plan(json!([task("one", "src/a"), task("two", "src/a")]), true)
        .await;
    let a = p["task_ids"][0].as_str().unwrap();
    let (s, t) = f.claim(a, "author").await;
    assert_eq!(s, 200, "{t}");
    let old_lease = t["lease"]["id"].clone();
    f.expire(a);
    // Failure must commit expiry even though revision validation fails.
    let (s, e) = f
        .action("author", &t, "renew", json!({"lease_id":old_lease}))
        .await;
    assert_eq!(s, 409, "{e}");
    assert_eq!(code(&e), "revision_conflict");
    let db = Connection::open(&f.path).unwrap();
    let body: String = db
        .query_row("SELECT body FROM tasks WHERE id=?1", [a], |r| r.get(0))
        .unwrap();
    let held: Value = serde_json::from_str(&body).unwrap();
    assert_eq!(held["recovery_required"], true);
    assert_eq!(held["stage"], "working");
    let t = f.task(a).await;
    let (s, e) = f
        .action("author", &t, "renew", json!({"lease_id":old_lease}))
        .await;
    assert_eq!(s, 409, "{e}");
    assert_eq!(code(&e), "recovery_required");
    let (s, e) = f
        .claim(p["task_ids"][1].as_str().unwrap(), "reviewer")
        .await;
    assert_eq!(s, 409, "{e}");
    assert_eq!(code(&e), "resource_conflict");
    let (s,t)=f.action("coord",&t,"recover",json!({"action":"transfer","reason":"interrupted","inspection_evidence":["workspace inspected"],"target_session_id":"reviewer","workspace":work("reviewer",a)})).await;
    assert_eq!(s, 200, "{t}");
    assert_ne!(t["lease"]["id"], old_lease);
    assert_eq!(t["owner_session_id"], "reviewer");
    let (s, e) = f
        .action(
            "author",
            &t,
            "checkpoint",
            json!({"lease_id":old_lease,"summary":"stale","current_commit":OID}),
        )
        .await;
    assert_eq!(s, 409, "{e}");
    assert_eq!(code(&e), "ownership_conflict");
    let restarted = router(f.config.clone(), Store::open(&f.path).unwrap());
    let saved = get(&restarted, "reviewer", &format!("/v1/tasks/{a}")).await;
    assert_eq!(saved, t);
    let expires: i64 = db
        .query_row(
            "SELECT COUNT(*) FROM events WHERE kind='lease.expired'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(expires, 1);
}

#[tokio::test]
async fn persisted_idempotency_is_bound_to_actor_path_and_canonical_body() {
    let f = Fixture::new().await;
    let p = f.plan(json!([task("one", "src/a")]), true).await;
    let id = p["task_ids"][0].as_str().unwrap();
    let t = f.task(id).await;
    let path = format!("/v1/tasks/{id}/claim");
    let body = json!({"expected_revision":t["revision"],"workspace":work("author",id)});
    let first = request(
        &f.app,
        "author",
        "POST",
        &path,
        body.clone(),
        Some("stable-key"),
    )
    .await;
    assert_eq!(first.0, 200, "{}", first.1);
    f.expire(id);
    let restarted = router(f.config.clone(), Store::open(&f.path).unwrap());
    let retry = request(
        &restarted,
        "author",
        "POST",
        &path,
        body.clone(),
        Some("stable-key"),
    )
    .await;
    assert_eq!(retry, first);
    let current = get(&restarted, "author", &format!("/v1/tasks/{id}")).await;
    assert_eq!(current["recovery_required"], true);
    let changed = request(
        &restarted,
        "author",
        "POST",
        &path,
        json!({"expected_revision":99,"workspace":work("author",id)}),
        Some("stable-key"),
    )
    .await;
    assert_eq!(changed.0, 409);
    assert_eq!(code(&changed.1), "idempotency_conflict");
    let wrong_path = request(
        &restarted,
        "author",
        "POST",
        &format!("/v1/tasks/{id}/renew"),
        body,
        Some("stable-key"),
    )
    .await;
    assert_eq!(wrong_path.0, 409);
    assert_eq!(code(&wrong_path.1), "idempotency_conflict");
    let db = Connection::open(&f.path).unwrap();
    let claims: i64 = db
        .query_row(
            "SELECT COUNT(*) FROM events WHERE kind='task.claimed'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(claims, 1);
    let body = json!({"name":"new"});
    let original = request(
        &f.app,
        "coord",
        "POST",
        "/v1/projects",
        body.clone(),
        Some("project-retry"),
    )
    .await;
    assert_eq!(original.0, 201);
    let mut downgraded = f.config.clone();
    downgraded.tokens[0].coordinator = false;
    let app = router(downgraded, Store::open(&f.path).unwrap());
    let denied = request(
        &app,
        "coord",
        "POST",
        "/v1/projects",
        body,
        Some("project-retry"),
    )
    .await;
    assert_eq!(denied.0, 403);
}

#[tokio::test]
async fn approval_dependency_dag_blockers_and_mapping_rules() {
    let f = Fixture::new().await;
    let mut b = task("b", "src/b");
    b["dependencies"] = json!(["a"]);
    let p = f.plan(json!([task("a", "src/a"), b]), false).await;
    let a = p["task_ids"][0].as_str().unwrap();
    let b = p["task_ids"][1].as_str().unwrap();
    let (s, e) = f.claim(a, "author").await;
    assert_eq!(s, 409, "{e}");
    let path = format!("/v1/plans/{}/approve", p["id"].as_str().unwrap());
    let approve = json!({"expected_revision":1,"message_ref":"chat:approval"});
    assert_eq!(post(&f.app, "author", &path, approve.clone()).await.0, 403);
    assert_eq!(post(&f.app, "other", &path, approve.clone()).await.0, 403);
    assert_eq!(post(&f.app, "coord", &path, approve).await.0, 200);
    let (s, e) = f.claim(b, "reviewer").await;
    assert_eq!(s, 409, "{e}");
    assert_eq!(code(&e), "dependency_unmet");
    let t = f.task(a).await;
    let (s, e) = f
        .action(
            "coord",
            &t,
            "dependencies",
            json!({"dependencies":[b],"reason":"cycle"}),
        )
        .await;
    assert_eq!(s, 409, "{e}");
    assert_eq!(code(&e), "dependency_cycle");
    let (s, t) = f
        .action("coord", &t, "block", json!({"reason":"waiting"}))
        .await;
    assert_eq!(s, 200, "{t}");
    assert_eq!(t["stage"], "ready");
    assert_eq!(f.claim(a, "author").await.0, 409);
    let (s, t) = f
        .action(
            "coord",
            &t,
            "unblock",
            json!({"blocker_id":t["blockers"][0]["id"],"reason":"available"}),
        )
        .await;
    assert_eq!(s, 200, "{t}");
    assert_eq!(f.claim(a, "author").await.0, 200);
    let ppath = format!("/v1/projects/{}/mappings", f.project);
    let (s, p) = post(
        &f.app,
        "author",
        &ppath,
        json!({"expected_revision":1,"machine":"author","checkout_path":"/tmp//repo/./"}),
    )
    .await;
    assert_eq!(s, 200, "{p}");
    let resolved = get(
        &f.app,
        "author",
        "/v1/projects/resolve?machine=author&path=%2Ftmp%2Frepo",
    )
    .await;
    assert_eq!(resolved["id"], f.project);
    let (s, e) = post(
        &f.app,
        "author",
        &ppath,
        json!({"expected_revision":p["revision"],"machine":"coord","checkout_path":"/tmp/repo"}),
    )
    .await;
    assert_eq!(s, 403, "{e}");
}

#[tokio::test]
async fn changes_requested_releases_holds_and_resubmission_clears_review() {
    let f = Fixture::new().await;
    let p = f.plan(json!([task("one", "src/a")]), true).await;
    let id = p["task_ids"][0].as_str().unwrap();
    let (_, t) = f.claim(id, "author").await;
    let (_, t) = f
        .action(
            "author",
            &t,
            "submit",
            json!({"lease_id":t["lease"]["id"],"commit":OID,"evidence":["tests"]}),
        )
        .await;
    let (_, t) = f
        .action("reviewer", &t, "review/claim", json!({"commit":OID}))
        .await;
    let (s,t)=f.action("reviewer",&t,"review/decide",json!({"lease_id":t["lease"]["id"],"commit":OID,"decision":"changes_requested","summary":"fix edge case","evidence":["repro"]})).await;
    assert_eq!(s, 200, "{t}");
    assert_eq!(t["stage"], "ready");
    assert!(t["owner_session_id"].is_null());
    let db = Connection::open(&f.path).unwrap();
    assert_eq!(
        db.query_row("SELECT COUNT(*) FROM reservations", [], |r| r
            .get::<_, i64>(0))
            .unwrap(),
        0
    );
    let (s, t) = f.claim(id, "author").await;
    assert_eq!(s, 200, "{t}");
    let (s, t) = f
        .action(
            "author",
            &t,
            "submit",
            json!({"lease_id":t["lease"]["id"],"commit":OID,"evidence":["fixed"]}),
        )
        .await;
    assert_eq!(s, 200, "{t}");
    assert!(t["review"].is_null());
}

#[test]
fn resource_normalization_and_configuration_validation() {
    use crate::model::{resource_conflicts, resources};
    let r =
        resources(&json!({"resources":[{"kind":"path","value":"src\\./parser.rs","mode":"file"}]}))
            .unwrap();
    assert_eq!(r[0]["value"], "src/parser.rs");
    for path in ["../src", "/src", "C:\\src", "\\\\host\\src", ""] {
        assert!(
            resources(&json!({"resources":[{"kind":"path","value":path,"mode":"file"}]})).is_err()
        );
    }
    assert!(resources(&json!({"resources":[{"kind":"path","value":"src","mode":"file"},{"kind":"path","value":"src/a","mode":"file"}]})).is_err());
    assert!(!resource_conflicts(
        &json!({"kind":"named","value":"a"}),
        &json!({"kind":"named","value":"a/b"})
    ));
    let mut c = config(PathBuf::from("/tmp/example"));
    assert!(c.validate().is_ok());
    c.listen = "0.0.0.0:8790".parse().unwrap();
    assert!(c.validate().is_err());
    c.listen = "127.0.0.1:8790".parse().unwrap();
    c.tokens[1].session_id = "coord".into();
    assert!(c.validate().is_err());
}

#[tokio::test]
async fn event_failure_rolls_back_state_reservations_and_idempotency() {
    let f = Fixture::new().await;
    let p = f.plan(json!([task("one", "src/a")]), true).await;
    let id = p["task_ids"][0].as_str().unwrap();
    let t = f.task(id).await;
    let db = Connection::open(&f.path).unwrap();
    db.execute_batch("CREATE TRIGGER fail_claim_event BEFORE INSERT ON events WHEN NEW.kind='task.claimed' BEGIN SELECT RAISE(ABORT,'injected'); END").unwrap();
    let path = format!("/v1/tasks/{id}/claim");
    let body = json!({"expected_revision":t["revision"],"workspace":work("author",id)});
    let (s, e) = request(
        &f.app,
        "author",
        "POST",
        &path,
        body.clone(),
        Some("retry-after-storage-failure"),
    )
    .await;
    assert_eq!(s, 500, "{e}");
    assert_eq!(code(&e), "internal_error");
    assert_eq!(f.task(id).await, t);
    assert_eq!(
        db.query_row("SELECT COUNT(*) FROM reservations", [], |r| r
            .get::<_, i64>(0))
            .unwrap(),
        0
    );
    assert_eq!(
        db.query_row(
            "SELECT COUNT(*) FROM idempotency WHERE key='retry-after-storage-failure'",
            [],
            |r| r.get::<_, i64>(0)
        )
        .unwrap(),
        0
    );
    db.execute_batch("DROP TRIGGER fail_claim_event").unwrap();
    assert_eq!(
        request(
            &f.app,
            "author",
            "POST",
            &path,
            body,
            Some("retry-after-storage-failure")
        )
        .await
        .0,
        200
    );
}

#[tokio::test]
async fn review_recovery_transfer_preserves_author_and_resume_replaces_lease() {
    let f = Fixture::new().await;
    let p = f.plan(json!([task("one", "src/a")]), true).await;
    let id = p["task_ids"][0].as_str().unwrap();
    let (_, t) = f.claim(id, "author").await;
    let (_, t) = f
        .action(
            "author",
            &t,
            "submit",
            json!({"lease_id":t["lease"]["id"],"commit":OID,"evidence":["tests"]}),
        )
        .await;
    let (status, reviewing) = f
        .action("reviewer", &t, "review/claim", json!({"commit":OID}))
        .await;
    assert_eq!(status, 200, "{reviewing}");
    f.expire(id);
    let t = f.task(id).await;
    let (s,e)=f.action("coord",&t,"recover",json!({"action":"transfer","reason":"interrupted","inspection_evidence":["inspected"],"target_session_id":"author"})).await;
    assert_eq!(s, 403, "{e}");
    let (s,t)=f.action("coord",&t,"recover",json!({"action":"transfer","reason":"interrupted","inspection_evidence":["inspected"],"target_session_id":"other"})).await;
    assert_eq!(s, 200, "{t}");
    assert_eq!(t["owner_session_id"], "author");
    assert_eq!(t["lease"]["session_id"], "other");
    assert_eq!(t["submission"]["commit"], OID);
    f.expire(id);
    let t = f.task(id).await;
    let old = t["lease"]["id"].clone();
    let (s, t) = f
        .action(
            "coord",
            &t,
            "recover",
            json!({"action":"resume","reason":"returned","inspection_evidence":["inspected"]}),
        )
        .await;
    assert_eq!(s, 200, "{t}");
    assert_ne!(old, t["lease"]["id"]);
    assert_eq!(t["lease"]["session_id"], "other");
    let (s,t)=f.action("other",&t,"review/decide",json!({"lease_id":t["lease"]["id"],"commit":OID,"decision":"approved","summary":"checked","evidence":["review"]})).await;
    assert_eq!(s, 200, "{t}");
    assert_eq!(t["stage"], "ready_to_merge");
}
