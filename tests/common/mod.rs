#![allow(dead_code)]

use agent_work_server::{Config, Store, Token, router};
use axum::{Router, body::Body, http::Request};
use http_body_util::BodyExt;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    path::PathBuf,
    sync::atomic::{AtomicU64, Ordering},
};
use tempfile::TempDir;
use tower::ServiceExt;

pub const COORD: &str = "qa-coordinator";
pub const OTHER_COORD: &str = "qa-other-coordinator";
pub const ALICE: &str = "qa-alice";
pub const BOB: &str = "qa-bob";
pub const REVIEWER: &str = "qa-reviewer";
pub const UNREGISTERED: &str = "qa-unregistered";
pub const A: &str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
pub const B: &str = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
pub const C: &str = "cccccccccccccccccccccccccccccccccccccccc";
static KEY: AtomicU64 = AtomicU64::new(1);

pub struct Fixture {
    pub app: Router,
    pub db: PathBuf,
    pub config: Config,
    pub project: Value,
    _temp: TempDir,
}

pub fn revision(v: &Value) -> i64 {
    v["revision"].as_i64().expect("object revision")
}
pub fn id(v: &Value) -> &str {
    v["id"].as_str().expect("object id")
}
pub fn lease(v: &Value) -> &str {
    v["lease"]["id"].as_str().expect("live lease")
}
pub fn path(value: &str, mode: &str) -> Value {
    json!({"kind":"path","value":value,"mode":mode})
}
pub fn named(value: &str) -> Value {
    json!({"kind":"named","value":value})
}
pub fn workspace(actor: &str, suffix: &str) -> Value {
    json!({"machine":actor,"path":format!("/tmp/qa/{actor}/{suffix}"),"branch":format!("qa-{suffix}"),"base_commit":A,"current_commit":A})
}
pub fn task(key: &str, resources: Vec<Value>, dependencies: Vec<&str>) -> Value {
    json!({"key":key,"title":key,"purpose":"Exercise approved behavior","acceptance_criteria":["Acceptance evidence recorded"],"declared_scope":format!("Scope for {key}"),"priority":0,"dependencies":dependencies,"resources":resources})
}

pub async fn request(
    app: &Router,
    actor: Option<&str>,
    method: &str,
    uri: &str,
    body: Option<Value>,
    key: Option<&str>,
) -> (u16, Value) {
    let mut req = Request::builder().method(method).uri(uri);
    if let Some(actor) = actor {
        req = req.header("Authorization", format!("Bearer {actor}"));
    }
    if let Some(key) = key {
        req = req.header("Idempotency-Key", key);
    }
    let req = req
        .header("Content-Type", "application/json")
        .body(Body::from(body.map(|v| v.to_string()).unwrap_or_default()))
        .unwrap();
    let response = app.clone().oneshot(req).await.expect("router request");
    let status = response.status().as_u16();
    let bytes = response.into_body().collect().await.unwrap().to_bytes();
    let value = serde_json::from_slice(&bytes).unwrap_or_else(|_| {
        panic!(
            "HTTP {status}: response is not contract JSON: {}",
            String::from_utf8_lossy(&bytes)
        )
    });
    (status, value)
}
pub async fn post(app: &Router, actor: &str, uri: &str, body: Value) -> (u16, Value) {
    let key = format!("qa-{}", KEY.fetch_add(1, Ordering::Relaxed));
    request(app, Some(actor), "POST", uri, Some(body), Some(&key)).await
}
pub fn ok(result: (u16, Value), expected: u16) -> Value {
    assert_eq!(result.0, expected, "unexpected response: {}", result.1);
    result.1
}
pub fn error(result: (u16, Value), status: u16, code: &str) -> Value {
    assert_eq!(result.0, status, "unexpected response: {}", result.1);
    assert_eq!(result.1["error"]["code"], code, "{}", result.1);
    assert!(
        result.1["error"]["message"]
            .as_str()
            .is_some_and(|v| !v.is_empty()),
        "missing error message"
    );
    assert!(
        result.1["error"]["details"].is_object(),
        "missing structured details"
    );
    result.1
}

impl Fixture {
    pub async fn new() -> Self {
        let temp = tempfile::tempdir().unwrap();
        let db = temp.path().join("work.sqlite");
        Store::init(&db).expect("temporary DB initialization");
        let config = Config {
            listen: "127.0.0.1:0".parse().unwrap(),
            database: db.clone(),
            tokens: [COORD, OTHER_COORD, ALICE, BOB, REVIEWER, UNREGISTERED]
                .iter()
                .map(|name| Token {
                    name: name.to_string(),
                    sha256: format!("{:x}", Sha256::digest(name.as_bytes())),
                    session_id: name.to_string(),
                    coordinator: matches!(*name, COORD | OTHER_COORD),
                })
                .collect(),
        };
        let app = router(config.clone(), Store::open(&db).unwrap());
        for actor in [COORD, OTHER_COORD, ALICE, BOB, REVIEWER] {
            ok(
                post(
                    &app,
                    actor,
                    "/v1/sessions",
                    json!({"provider":"codex","machine":actor,"native_chat_id":null}),
                )
                .await,
                201,
            );
        }
        let project = ok(
            post(&app, COORD, "/v1/projects", json!({"name":"QA project"})).await,
            201,
        );
        Self {
            app,
            db,
            config,
            project,
            _temp: temp,
        }
    }
    pub fn project_id(&self) -> &str {
        id(&self.project)
    }
    pub fn restart(&mut self) {
        self.app = router(
            self.config.clone(),
            Store::open(&self.db).expect("reopen initialized DB"),
        );
    }
    pub async fn get(&self, uri: &str) -> Value {
        ok(
            request(&self.app, Some(COORD), "GET", uri, None, None).await,
            200,
        )
    }
    pub async fn task(&self, task: &Value) -> Value {
        self.get(&format!("/v1/tasks/{}", id(task))).await
    }
    pub async fn propose_in(&self, project: &str, tasks: Vec<Value>) -> Value {
        ok(post(&self.app,ALICE,&format!("/v1/projects/{project}/plans"),json!({"title":"QA bounded plan","scope":"Test approved boundaries","acceptance_criteria":["Invariants hold"],"tasks":tasks})).await,201)
    }
    pub async fn propose(&self, tasks: Vec<Value>) -> Value {
        self.propose_in(self.project_id(), tasks).await
    }
    pub async fn approve(&self, plan: &Value) -> Value {
        ok(post(&self.app,COORD,&format!("/v1/plans/{}/approve",id(plan)),json!({"expected_revision":revision(plan),"message_ref":"test:user-approved-message"})).await,200)
    }
    pub async fn tasks_for(&self, plan: &Value) -> Vec<Value> {
        let mut tasks = Vec::new();
        for task_id in plan["task_ids"].as_array().expect("task IDs") {
            tasks.push(
                self.get(&format!("/v1/tasks/{}", task_id.as_str().unwrap()))
                    .await,
            );
        }
        tasks
    }
    pub async fn approved(&self, tasks: Vec<Value>) -> Vec<Value> {
        let plan = self.propose(tasks).await;
        let plan = self.approve(&plan).await;
        self.tasks_for(&plan).await
    }
    pub async fn act(
        &self,
        actor: &str,
        task: &Value,
        action: &str,
        mut body: Value,
    ) -> (u16, Value) {
        body["expected_revision"] = json!(revision(task));
        post(
            &self.app,
            actor,
            &format!("/v1/tasks/{}/{action}", id(task)),
            body,
        )
        .await
    }
    pub async fn claim(&self, actor: &str, task: &Value) -> Value {
        ok(
            self.act(
                actor,
                task,
                "claim",
                json!({"workspace":workspace(actor,id(task))}),
            )
            .await,
            200,
        )
    }
    pub async fn submit(&self, task: &Value) -> Value {
        ok(
            self.act(
                ALICE,
                task,
                "submit",
                json!({"lease_id":lease(task),"commit":A,"evidence":["test:implementation-log"]}),
            )
            .await,
            200,
        )
    }
    pub async fn reviewed(&self, task: &Value) -> Value {
        let working = self.claim(ALICE, task).await;
        let submitted = self.submit(&working).await;
        let reviewing = ok(
            self.act(REVIEWER, &submitted, "review/claim", json!({"commit":A}))
                .await,
            200,
        );
        ok(self.act(REVIEWER,&reviewing,"review/decide",json!({"lease_id":lease(&reviewing),"commit":A,"decision":"approved","summary":"Verified acceptance","evidence":["test:review-log"]})).await,200)
    }
    pub async fn integrate(&self, task: &Value) -> Value {
        ok(self.act(COORD,task,"integrate",json!({"commit":A,"validation_evidence":["test:validation-log"],"authorization_ref":"test:user-merge-approval"})).await,200)
    }
    pub async fn complete(&self, task: &Value) -> Value {
        ok(self.act(COORD,task,"complete",json!({"lease_id":lease(task),"reviewed_commit":A,"resulting_commit":B,"evidence":["test:acceptance-log"]})).await,200)
    }
    pub async fn events(&self) -> Value {
        self.get(&format!(
            "/v1/projects/{}/events?after=0&limit=500",
            self.project_id()
        ))
        .await
    }

    /// Test-only clock control, never used against a live DB. Supports either normalized
    /// lease rows or JSON state cells; fails explicitly when a new schema needs an adapter.
    pub fn expire(&self, task: &Value) {
        fn rewrite(v: &mut Value, target: &str) -> bool {
            let mut changed = false;
            if v.is_object()
                && v.get("id").and_then(Value::as_str) == Some(target)
                && v.get("expires_at").is_some()
            {
                v["expires_at"] = json!("2000-01-01T00:00:00Z");
                changed = true;
            }
            match v {
                Value::Object(m) => {
                    for (key, child) in m.iter_mut() {
                        if !matches!(
                            key.as_str(),
                            "events" | "idempotency" | "responses" | "response"
                        ) {
                            changed |= rewrite(child, target)
                        }
                    }
                }
                Value::Array(a) => {
                    for child in a {
                        changed |= rewrite(child, target)
                    }
                }
                _ => {}
            }
            changed
        }
        let conn = rusqlite::Connection::open(&self.db).unwrap();
        let tables: Vec<String> = conn
            .prepare(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'",
            )
            .unwrap()
            .query_map([], |r| r.get(0))
            .unwrap()
            .map(Result::unwrap)
            .collect();
        let mut changed = 0;
        for table in tables {
            if table.to_lowercase().contains("event") || table.to_lowercase().contains("idempot") {
                continue;
            }
            let quoted = format!("\"{}\"", table.replace('"', "\"\""));
            let mut statement = conn
                .prepare(&format!("SELECT rowid,* FROM {quoted}"))
                .unwrap();
            let names = statement
                .column_names()
                .iter()
                .map(|s| s.to_string())
                .collect::<Vec<_>>();
            let count = names.len();
            let rows = statement
                .query_map([], |r| {
                    Ok((
                        r.get::<_, i64>(0)?,
                        (1..count)
                            .map(|i| r.get::<_, String>(i).ok())
                            .collect::<Vec<_>>(),
                    ))
                })
                .unwrap()
                .collect::<Result<Vec<_>, _>>()
                .unwrap();
            drop(statement);
            for (rowid, values) in rows {
                let matching = values.iter().flatten().any(|v| v == lease(task));
                for (offset, value) in values.iter().enumerate() {
                    let Some(value) = value else { continue };
                    let column = &names[offset + 1];
                    if column.to_lowercase().contains("response") {
                        continue;
                    }
                    let replacement = if matching && column == "expires_at" {
                        Some("2000-01-01T00:00:00Z".to_string())
                    } else if let Ok(mut data) = serde_json::from_str::<Value>(value) {
                        if rewrite(&mut data, lease(task)) {
                            Some(data.to_string())
                        } else {
                            None
                        }
                    } else {
                        None
                    };
                    if let Some(replacement) = replacement {
                        let column = column.replace('"', "\"\"");
                        changed += conn
                            .execute(
                                &format!("UPDATE {quoted} SET \"{column}\"=?1 WHERE rowid=?2"),
                                rusqlite::params![replacement, rowid],
                            )
                            .unwrap();
                    }
                }
            }
        }
        assert!(
            changed > 0,
            "expiry fixture cannot find lease in temporary SQLite schema; adapt tests/common only"
        );
    }
}
