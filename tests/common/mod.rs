#![allow(dead_code)]
use agent_work_server::{Config, Store, Token, router};
use axum::{Router, body::Body, http::Request};
use http_body_util::BodyExt;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::sync::atomic::{AtomicU64, Ordering};
use tempfile::TempDir;
use tower::ServiceExt;

pub const A: &str = "qa-session-a";
pub const B: &str = "qa-session-b";
pub const UNREGISTERED: &str = "qa-session-unregistered";
static KEY: AtomicU64 = AtomicU64::new(1);
pub fn id(v: &Value) -> &str {
    v["id"].as_str().expect("id")
}
pub fn rev(v: &Value) -> i64 {
    v["revision"].as_i64().expect("revision")
}
pub fn ok(result: (u16, Value), status: u16) -> Value {
    assert_eq!(result.0, status, "{}", result.1);
    result.1
}
pub fn error(result: (u16, Value), status: u16, code: &str) -> Value {
    assert_eq!(result.0, status, "{}", result.1);
    assert_eq!(result.1["error"]["code"], code, "{}", result.1);
    assert!(
        result.1["error"]["message"]
            .as_str()
            .is_some_and(|s| !s.is_empty())
    );
    assert!(result.1["error"]["details"].is_object());
    result.1
}
pub async fn raw(
    app: &Router,
    actor: Option<&str>,
    method: &str,
    path: &str,
    body: &str,
    key: Option<&str>,
) -> (u16, Value) {
    raw_as(app, actor, actor, method, path, body, key).await
}
pub async fn raw_as(
    app: &Router,
    credential: Option<&str>,
    session: Option<&str>,
    method: &str,
    path: &str,
    body: &str,
    key: Option<&str>,
) -> (u16, Value) {
    let mut request = Request::builder()
        .method(method)
        .uri(path)
        .header("Content-Type", "application/json");
    if let Some(credential) = credential {
        request = request.header("Authorization", format!("Bearer {credential}"));
    }
    if let Some(session) = session {
        request = request.header("X-Agent-Session", session);
    }
    if let Some(key) = key {
        request = request.header("Idempotency-Key", key);
    }
    let response = app
        .clone()
        .oneshot(request.body(Body::from(body.to_string())).unwrap())
        .await
        .unwrap();
    let status = response.status().as_u16();
    let bytes = response.into_body().collect().await.unwrap().to_bytes();
    let value = serde_json::from_slice(&bytes).unwrap_or_else(|_| {
        panic!(
            "HTTP {status} is not JSON: {}",
            String::from_utf8_lossy(&bytes)
        )
    });
    (status, value)
}
pub async fn request(
    app: &Router,
    actor: &str,
    method: &str,
    path: &str,
    body: Value,
    key: &str,
) -> (u16, Value) {
    raw(app, Some(actor), method, path, &body.to_string(), Some(key)).await
}
pub async fn post(app: &Router, actor: &str, path: &str, body: Value) -> (u16, Value) {
    request(
        app,
        actor,
        "POST",
        path,
        body,
        &format!("qa-{}", KEY.fetch_add(1, Ordering::Relaxed)),
    )
    .await
}
pub struct Fixture {
    pub app: Router,
    pub config: Config,
    pub project: Value,
    pub temp: TempDir,
}
impl Fixture {
    pub async fn new() -> Self {
        let temp = tempfile::tempdir().unwrap();
        let database = temp.path().join("board.sqlite");
        Store::init(&database).expect("init temporary minimal schema");
        let config = Config {
            listen: "127.0.0.1:0".parse().unwrap(),
            database,
            tokens: [A, B, UNREGISTERED]
                .iter()
                .map(|actor| Token {
                    name: actor.to_string(),
                    sha256: format!("{:x}", Sha256::digest(actor.as_bytes())),
                    machine: actor.to_string(),
                })
                .collect(),
        };
        let app = router(config.clone(), Store::open(&config.database).unwrap());
        for actor in [A, B] {
            ok(post(&app,actor,"/v1/sessions",json!({"provider":"codex","machine":actor,"native_chat_id":format!("local:{actor}")})).await,201);
        }
        let project = ok(
            post(
                &app,
                A,
                "/v1/projects",
                json!({"name":"Ownership board QA"}),
            )
            .await,
            201,
        );
        Self {
            app,
            config,
            project,
            temp,
        }
    }
    pub fn pid(&self) -> &str {
        id(&self.project)
    }
    pub async fn get(&self, path: &str) -> Value {
        ok(raw(&self.app, Some(A), "GET", path, "", None).await, 200)
    }
    pub async fn current(&self, t: &Value) -> Value {
        self.get(&format!("/v1/tasks/{}", id(t))).await
    }
    pub async fn create_in(&self, project: &str, title: &str, paths: Vec<&str>) -> Value {
        ok(
            post(
                &self.app,
                B,
                &format!("/v1/projects/{project}/tasks"),
                json!({"title":title,"paths":paths}),
            )
            .await,
            201,
        )
    }
    pub async fn create(&self, title: &str, paths: Vec<&str>) -> Value {
        self.create_in(self.pid(), title, paths).await
    }
    pub async fn act(&self, actor: &str, t: &Value, action: &str, mut body: Value) -> (u16, Value) {
        body["expected_revision"] = json!(rev(t));
        post(
            &self.app,
            actor,
            &format!("/v1/tasks/{}/{action}", id(t)),
            body,
        )
        .await
    }
    pub async fn claim(&self, actor: &str, t: &Value) -> Value {
        ok(self.act(actor, t, "claim", json!({})).await, 200)
    }
    pub async fn events(&self) -> Value {
        self.get(&format!("/v1/projects/{}/events?limit=500", self.pid()))
            .await
    }
    pub fn restart(&mut self) {
        self.app = router(
            self.config.clone(),
            Store::open(&self.config.database).unwrap(),
        );
    }
    /// Clock control is limited to the test DB's task JSON. No events, retries,
    /// revision, or other task data is changed. Schema adapter fails explicitly.
    pub fn make_stale(&self, t: &Value) {
        self.set_last_seen(t, "2000-01-01T00:00:00Z");
    }
    pub fn set_last_seen(&self, t: &Value, timestamp: &str) {
        let connection = rusqlite::Connection::open(&self.config.database).unwrap();
        let text: String = connection
            .query_row("SELECT body FROM tasks WHERE id=?1", [id(t)], |r| r.get(0))
            .expect("temporary task JSON schema");
        let mut task: Value = serde_json::from_str(&text).unwrap();
        task["owner_last_seen_at"] = json!(timestamp);
        assert_eq!(
            connection
                .execute(
                    "UPDATE tasks SET body=?1 WHERE id=?2",
                    rusqlite::params![task.to_string(), id(t)]
                )
                .unwrap(),
            1
        );
    }
}
