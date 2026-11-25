use crate::{Error, Result, Token, model::*};
use rusqlite::{
    Connection, OpenFlags, OptionalExtension, Transaction, TransactionBehavior, params,
};
use serde_json::{Value, json};
use std::{
    path::Path,
    sync::{Arc, Mutex},
    time::Duration,
};

#[derive(Clone)]
pub struct Store {
    db: Arc<Mutex<Connection>>,
}
fn connect(path: &Path, create: bool) -> anyhow::Result<Connection> {
    let flags = OpenFlags::SQLITE_OPEN_READ_WRITE
        | if create {
            OpenFlags::SQLITE_OPEN_CREATE
        } else {
            OpenFlags::empty()
        };
    let db = Connection::open_with_flags(path, flags)?;
    db.busy_timeout(Duration::from_secs(5))?;
    db.pragma_update(None, "foreign_keys", true)?;
    Ok(db)
}
impl Store {
    pub fn init(path: &Path) -> anyhow::Result<()> {
        // Exclusive file creation protects even empty existing stores from accidental initialization.
        let file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(path)?;
        drop(file);
        let db = connect(path, false)?;
        let tx = db.unchecked_transaction()?;
        tx.execute_batch(include_str!("schema.sql"))?;
        tx.commit()?;
        Ok(())
    }
    pub fn open(path: &Path) -> anyhow::Result<Self> {
        let db = connect(path, false)?;
        anyhow::ensure!(
            db.pragma_query_value(None, "user_version", |r| r.get::<_, i64>(0))? == 1,
            "unsupported database schema"
        );
        db.query_row("SELECT COUNT(*) FROM tasks", [], |r| r.get::<_, i64>(0))?;
        Ok(Self {
            db: Arc::new(Mutex::new(db)),
        })
    }
    pub(crate) fn request(
        &self,
        actor: Token,
        method: String,
        path: String,
        query: Vec<(String, String)>,
        body: Value,
        key: Option<String>,
    ) -> Result<(u16, Value)> {
        let mut db = self.db.lock().map_err(|_| Error::internal())?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let at = now();
        reconcile(&tx, at)?;
        // A savepoint isolates the action from expiry reconciliation. Rejections roll
        // back the entire action while still committing new recovery holds/events.
        tx.execute_batch("SAVEPOINT action")?;
        let result = (|| {
            if method == "GET" {
                return Ok((200, read(&tx, &actor, &path, &query)?));
            }
            if method != "POST" {
                return Err(Error::not_found());
            }
            let key = key
                .filter(|s| !s.trim().is_empty() && s.len() <= 128)
                .ok_or_else(|| {
                    Error::invalid("Idempotency-Key is required and must be at most 128 characters")
                })?;
            if !body.is_object() {
                return Err(Error::invalid("JSON body must be an object"));
            }
            if path != "/v1/sessions" {
                load(&tx, "sessions", &actor.session_id).map_err(|e| {
                    if e.status == 404 {
                        Error::forbidden()
                    } else {
                        e
                    }
                })?;
            }
            replay_authority(&tx, &actor, &path)?;
            let canonical = serde_json::to_string(&body)?;
            let cached = tx.query_row("SELECT method,path,body,status,response FROM idempotency WHERE session_id=?1 AND key=?2", params![actor.session_id,key], |r| Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?,r.get::<_,String>(2)?,r.get::<_,u16>(3)?,r.get::<_,String>(4)?))).optional()?;
            if let Some((m, p, b, status, response)) = cached {
                if m != method || p != path || b != canonical {
                    return Err(Error::conflict(
                        "idempotency_conflict",
                        "Key was used for a different request",
                    ));
                }
                return Ok((status, serde_json::from_str(&response)?));
            }
            let (status, response) = crate::mutations::mutate(&tx, &actor, &path, &body, at)?;
            tx.execute("INSERT INTO idempotency(session_id,key,method,path,body,status,response) VALUES(?1,?2,?3,?4,?5,?6,?7)",params![actor.session_id,key,method,path,canonical,status,serde_json::to_string(&response)?])?;
            Ok((status, response))
        })();
        if result.is_err() {
            tx.execute_batch("ROLLBACK TO action")?;
        }
        tx.execute_batch("RELEASE action")?;
        tx.commit()?;
        result
    }
}
// Replays bypass changing lease/revision checks, never credential capability.
fn replay_authority(db: &Connection, actor: &Token, path: &str) -> Result<()> {
    let parts = path.trim_start_matches('/').split('/').collect::<Vec<_>>();
    match parts.as_slice() {
        ["v1", "projects"] if !actor.coordinator => Err(Error::forbidden()),
        ["v1", "plans", id, "approve" | "tasks"] => {
            let p = load(db, "plans", id)?;
            coordinator(
                db,
                actor,
                p["project_id"].as_str().ok_or_else(Error::internal)?,
            )
        }
        [
            "v1",
            "tasks",
            id,
            "dependencies" | "integrate" | "complete" | "cancel" | "recover",
        ] => {
            let t = load(db, "tasks", id)?;
            coordinator(
                db,
                actor,
                t["project_id"].as_str().ok_or_else(Error::internal)?,
            )
        }
        _ => Ok(()),
    }
}
pub(crate) fn load(db: &Connection, table: &str, id: &str) -> Result<Value> {
    // All table names are compile-time constants selected internally.
    let body: String = db
        .query_row(
            &format!("SELECT body FROM {table} WHERE id=?1"),
            [id],
            |r| r.get(0),
        )
        .optional()?
        .ok_or_else(Error::not_found)?;
    let mut v: Value = serde_json::from_str(&body)?;
    if table == "tasks" {
        let lease=db.query_row("SELECT id,session_id,kind,expires_at FROM leases WHERE task_id=?1",[id],|r|Ok(json!({"id":r.get::<_,String>(0)?,"session_id":r.get::<_,String>(1)?,"kind":r.get::<_,String>(2)?,"expires_at":r.get::<_,String>(3)?}))).optional()?;
        v["lease"] = lease.unwrap_or(Value::Null);
    }
    Ok(v)
}
pub(crate) fn all(db: &Connection, table: &str) -> Result<Vec<Value>> {
    let ids = db
        .prepare(&format!("SELECT id FROM {table} ORDER BY rowid"))?
        .query_map([], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    ids.iter().map(|id| load(db, table, id)).collect()
}
pub(crate) fn save(db: &Connection, table: &str, v: &Value) -> Result<()> {
    let body = serde_json::to_string(v)?;
    match table {
        "sessions" | "projects" => {
            db.execute(&format!("INSERT INTO {table}(id,body) VALUES(?1,?2) ON CONFLICT(id) DO UPDATE SET body=excluded.body"),params![v["id"].as_str(),body])?;
        }
        "plans" => {
            db.execute("INSERT INTO plans(id,project_id,body) VALUES(?1,?2,?3) ON CONFLICT(id) DO UPDATE SET body=excluded.body",params![v["id"].as_str(),v["project_id"].as_str(),body])?;
        }
        "tasks" => {
            db.execute("INSERT INTO tasks(id,project_id,plan_id,body) VALUES(?1,?2,?3,?4) ON CONFLICT(id) DO UPDATE SET body=excluded.body",params![v["id"].as_str(),v["project_id"].as_str(),v["plan_id"].as_str(),body])?;
            db.execute("DELETE FROM leases WHERE task_id=?1", [v["id"].as_str()])?;
            if !v["lease"].is_null() {
                let l = &v["lease"];
                db.execute("INSERT INTO leases(id,task_id,session_id,kind,expires_at) VALUES(?1,?2,?3,?4,?5)",params![l["id"].as_str(),v["id"].as_str(),l["session_id"].as_str(),l["kind"].as_str(),l["expires_at"].as_str()])?;
            }
        }
        _ => return Err(Error::internal()),
    }
    Ok(())
}
pub(crate) fn event(
    db: &Connection,
    project: Option<&str>,
    task: Option<&str>,
    actor: &str,
    kind: &str,
    data: &Value,
    at: i64,
) -> Result<()> {
    db.execute("INSERT INTO events(project_id,task_id,actor_session_id,kind,data,created_at) VALUES(?1,?2,?3,?4,?5,?6)",params![project,task,actor,kind,serde_json::to_string(data)?,stamp(at)])?;
    Ok(())
}
fn reconcile(db: &Transaction<'_>, at: i64) -> Result<()> {
    for mut t in all(db, "tasks")? {
        if t["lease"].is_null() || t["recovery_required"] == true {
            continue;
        }
        let expiration = chrono::DateTime::parse_from_rfc3339(
            t["lease"]["expires_at"]
                .as_str()
                .ok_or_else(Error::internal)?,
        )
        .map_err(|_| Error::internal())?
        .timestamp();
        if at >= expiration {
            t["recovery_required"] = json!(true);
            bump(&mut t);
            save(db, "tasks", &t)?;
            event(
                db,
                t["project_id"].as_str(),
                t["id"].as_str(),
                "system",
                "lease.expired",
                &json!({"lease_id":t["lease"]["id"],"revision":t["revision"]}),
                at,
            )?;
        }
    }
    Ok(())
}
pub(crate) fn coordinator(db: &Connection, actor: &Token, project: &str) -> Result<()> {
    let p = load(db, "projects", project)?;
    if !actor.coordinator || p["coordinator_session_id"] != actor.session_id {
        return Err(Error::forbidden());
    }
    Ok(())
}
pub(crate) fn deps_done(db: &Connection, t: &Value) -> Result<()> {
    for d in t["dependencies"].as_array().ok_or_else(Error::internal)? {
        if load(db, "tasks", d.as_str().ok_or_else(Error::internal)?)?["stage"] != "done" {
            return Err(Error::conflict(
                "dependency_unmet",
                "Dependencies are not complete",
            ));
        }
    }
    Ok(())
}
pub(crate) fn available(db: &Connection, t: &Value) -> Result<()> {
    let rows = db
        .prepare("SELECT task_id,project_id,resource FROM reservations WHERE task_id<>?1")?
        .query_map([t["id"].as_str()], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, String>(2)?,
            ))
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for (task, project, body) in rows {
        let held: Value = serde_json::from_str(&body)?;
        for requested in t["resources"].as_array().ok_or_else(Error::internal)? {
            if (held["kind"] == "named" || Some(project.as_str()) == t["project_id"].as_str())
                && resource_conflicts(&held, requested)
            {
                let other = load(db, "tasks", &task)?;
                let mut e =
                    Error::conflict("resource_conflict", "Reservation overlaps active work");
                e.details = json!({"task_id":task,"owner_session_id":other["owner_session_id"],"resource":held,"current_revision":other["revision"]});
                return Err(e);
            }
        }
    }
    Ok(())
}
pub(crate) fn reserve(db: &Connection, t: &Value) -> Result<()> {
    available(db, t)?;
    for r in t["resources"].as_array().ok_or_else(Error::internal)? {
        db.execute(
            "INSERT OR IGNORE INTO reservations(task_id,project_id,resource) VALUES(?1,?2,?3)",
            params![
                t["id"].as_str(),
                t["project_id"].as_str(),
                serde_json::to_string(r)?
            ],
        )?;
    }
    Ok(())
}
pub(crate) fn release(db: &Connection, t: &Value) -> Result<()> {
    db.execute(
        "DELETE FROM reservations WHERE task_id=?1",
        [t["id"].as_str()],
    )?;
    db.execute(
        "DELETE FROM integration_slots WHERE task_id=?1",
        [t["id"].as_str()],
    )?;
    Ok(())
}
fn project_tasks(db: &Connection, project: &str, stage: Option<&str>) -> Result<Vec<Value>> {
    load(db, "projects", project)?;
    let mut tasks = all(db, "tasks")?
        .into_iter()
        .filter(|t| t["project_id"] == project && stage.is_none_or(|s| t["stage"] == s))
        .collect::<Vec<_>>();
    // Stable sort retains creation order from rowid.
    tasks.sort_by_key(|t| std::cmp::Reverse(t["priority"].as_i64().unwrap_or(0)));
    Ok(tasks)
}
fn executable(db: &Connection, t: &Value) -> bool {
    t["stage"] == "ready"
        && t["recovery_required"] == false
        && t["blockers"].as_array().is_some_and(Vec::is_empty)
        && t["lease"].is_null()
        && load(db, "plans", t["plan_id"].as_str().unwrap_or(""))
            .is_ok_and(|p| p["status"] == "approved")
        && deps_done(db, t).is_ok()
        && available(db, t).is_ok()
}
fn list(v: Vec<Value>) -> Value {
    json!({"items":v,"next_after":null})
}
fn read(db: &Connection, actor: &Token, path: &str, q: &[(String, String)]) -> Result<Value> {
    let parts = path.trim_start_matches('/').split('/').collect::<Vec<_>>();
    let query = |key: &str| q.iter().find(|(k, _)| k == key).map(|(_, v)| v.as_str());
    if parts.as_slice() == ["v1", "health"] {
        db.query_row("SELECT 1", [], |r| r.get::<_, i32>(0))?;
        return Ok(json!({"status":"ok","api_version":1}));
    }
    let session = load(db, "sessions", &actor.session_id)?;
    match parts.as_slice() {
        ["v1", "sessions", "me"] => Ok(session),
        ["v1", "projects"] => Ok(list(all(db, "projects")?)),
        ["v1", "projects", "resolve"] => {
            let machine = query("machine").ok_or_else(|| Error::invalid("machine is required"))?;
            let path = absolute(query("path").ok_or_else(|| Error::invalid("path is required"))?)?;
            let id: String = db
                .query_row(
                    "SELECT project_id FROM mappings WHERE machine=?1 AND checkout_path=?2",
                    params![machine, path],
                    |r| r.get(0),
                )
                .optional()?
                .ok_or_else(Error::not_found)?;
            load(db, "projects", &id)
        }
        ["v1", "projects", p] => load(db, "projects", p),
        ["v1", "plans", p] => load(db, "plans", p),
        ["v1", "tasks", t] => load(db, "tasks", t),
        ["v1", "projects", p, "mappings"] => {
            load(db, "projects", p)?;
            let items=db.prepare("SELECT machine,checkout_path,created_by FROM mappings WHERE project_id=?1 ORDER BY machine,checkout_path")?.query_map([p],|r|Ok(json!({"project_id":p,"machine":r.get::<_,String>(0)?,"checkout_path":r.get::<_,String>(1)?,"created_by":r.get::<_,String>(2)?})))?.collect::<rusqlite::Result<Vec<_>>>()?;
            Ok(list(items))
        }
        ["v1", "projects", p, "plans"] => {
            load(db, "projects", p)?;
            Ok(list(
                all(db, "plans")?
                    .into_iter()
                    .filter(|v| v["project_id"] == *p)
                    .collect(),
            ))
        }
        ["v1", "projects", p, "tasks"] => Ok(list(project_tasks(db, p, query("stage"))?)),
        ["v1", "projects", p, "ready"] => Ok(list(
            project_tasks(db, p, None)?
                .into_iter()
                .filter(|t| executable(db, t))
                .collect(),
        )),
        ["v1", "projects", p, kind @ ("status" | "context")] => {
            let tasks = project_tasks(db, p, None)?;
            let slot = db
                .query_row(
                    "SELECT task_id FROM integration_slots WHERE project_id=?1",
                    [p],
                    |r| r.get::<_, String>(0),
                )
                .optional()?;
            let integration = match slot {
                Some(id) => {
                    let t = load(db, "tasks", &id)?;
                    json!({"task_id":id,"session_id":t["lease"]["session_id"],"lease_id":t["lease"]["id"],"expires_at":t["lease"]["expires_at"],"recovery_required":t["recovery_required"]})
                }
                None => Value::Null,
            };
            let plans = all(db, "plans")?
                .into_iter()
                .filter(|v| v["project_id"] == *p)
                .collect::<Vec<_>>();
            let mut out = json!({"project":load(db,"projects",p)?,"tasks":tasks,"plans":plans,"integration":integration});
            if *kind == "context" {
                out["session"] = session;
                out["ready_task_ids"] = json!(
                    tasks
                        .iter()
                        .filter(|t| executable(db, t))
                        .map(|t| t["id"].clone())
                        .collect::<Vec<_>>()
                );
                out["owned_task_ids"] = json!(
                    tasks
                        .iter()
                        .filter(|t| t["owner_session_id"] == actor.session_id
                            || t["lease"]["session_id"] == actor.session_id)
                        .map(|t| t["id"].clone())
                        .collect::<Vec<_>>()
                );
                out["review_task_ids"] = json!(
                    tasks
                        .iter()
                        .filter(|t| t["stage"] == "review")
                        .map(|t| t["id"].clone())
                        .collect::<Vec<_>>()
                );
                out["recovery_task_ids"] = json!(
                    tasks
                        .iter()
                        .filter(|t| t["recovery_required"] == true)
                        .map(|t| t["id"].clone())
                        .collect::<Vec<_>>()
                );
                out["latest_event_id"] = json!(db.query_row(
                    "SELECT COALESCE(MAX(id),0) FROM events WHERE project_id=?1",
                    [p],
                    |r| r.get::<_, i64>(0)
                )?);
            }
            Ok(out)
        }
        ["v1", "projects", p, "events"] => {
            load(db, "projects", p)?;
            let after = query("after")
                .unwrap_or("0")
                .parse::<i64>()
                .ok()
                .filter(|v| *v >= 0)
                .ok_or_else(|| Error::invalid("Invalid after cursor"))?;
            let limit = query("limit")
                .unwrap_or("100")
                .parse::<i64>()
                .ok()
                .filter(|v| *v > 0 && *v <= 500)
                .ok_or_else(|| Error::invalid("Invalid event limit"))?;
            let task = query("task_id");
            if let Some(id) = task {
                if load(db, "tasks", id)?["project_id"] != *p {
                    return Err(Error::not_found());
                }
            }
            let items=db.prepare("SELECT id,task_id,actor_session_id,kind,data,created_at FROM events WHERE project_id=?1 AND id>?2 AND (?3 IS NULL OR task_id=?3) ORDER BY id LIMIT ?4")?.query_map(params![p,after,task,limit],|r|Ok((r.get::<_,i64>(0)?,r.get::<_,Option<String>>(1)?,r.get::<_,String>(2)?,r.get::<_,String>(3)?,r.get::<_,String>(4)?,r.get::<_,String>(5)?)))?.collect::<rusqlite::Result<Vec<_>>>()?.into_iter().map(|(id,task,actor,kind,data,created)|Ok(json!({"id":id,"project_id":p,"task_id":task,"actor_session_id":actor,"kind":kind,"data":serde_json::from_str::<Value>(&data)?,"created_at":created}))).collect::<Result<Vec<_>>>()?;
            Ok(
                json!({"next_after":items.last().map(|e|e["id"].clone()).unwrap_or(json!(after)),"items":items}),
            )
        }
        _ => Err(Error::not_found()),
    }
}
