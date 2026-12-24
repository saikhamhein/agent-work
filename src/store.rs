use crate::{Error, Result, auth::Actor, model::*};
use rusqlite::{Connection, OpenFlags, OptionalExtension, TransactionBehavior, params};
use serde::Serialize;
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    os::unix::fs::OpenOptionsExt,
    path::Path,
    sync::{Arc, Mutex},
    time::Duration,
};

#[derive(Clone)]
pub struct Store {
    db: Arc<Mutex<Connection>>,
}
fn connect(path: &Path) -> anyhow::Result<Connection> {
    let db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_WRITE)?;
    db.busy_timeout(Duration::from_secs(5))?;
    db.pragma_update(None, "foreign_keys", true)?;
    Ok(db)
}
impl Store {
    pub fn init(path: &Path) -> anyhow::Result<()> {
        anyhow::ensure!(path.is_absolute(), "database must be absolute");
        drop(
            std::fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .mode(0o600)
                .open(path)?,
        );
        let mut db = connect(path)?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        tx.execute_batch(include_str!("schema.sql"))?;
        tx.execute_batch(include_str!("feedback_schema.sql"))?;
        tx.commit()?;
        Ok(())
    }
    /// Explicitly upgrade schema 2; never called by open/check/serve.
    /// Returns true if migrated, false if already at schema 3.
    pub fn migrate(path: &Path) -> anyhow::Result<bool> {
        anyhow::ensure!(path.is_absolute(), "database must be absolute");
        // READ_WRITE without CREATE refuses a missing database.
        let mut db = connect(path)?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let version = tx.pragma_query_value(None, "user_version", |r| r.get::<_, i64>(0))?;
        anyhow::ensure!(
            matches!(version, 2 | 3),
            "unsupported database schema {version}; migration requires schema 2 or 3"
        );
        // Verify the legacy tables before changing anything; a mislabeled or partial
        // database must not be reported as successfully migrated.
        for sql in [
            "SELECT id,body FROM sessions LIMIT 0",
            "SELECT id,body FROM projects LIMIT 0",
            "SELECT id,project_id,body FROM tasks LIMIT 0",
            "SELECT machine,checkout_path,project_id,created_by FROM mappings LIMIT 0",
            "SELECT id,project_id,task_id,actor_session_id,kind,data,created_at FROM events LIMIT 0",
            "SELECT session_id,key,method,path,body,status,response FROM idempotency LIMIT 0",
        ] {
            tx.prepare(sql)?;
        }
        if version == 2 {
            tx.execute_batch(include_str!("feedback_schema.sql"))?;
        } else {
            validate_feedback_schema(&tx)?;
        }
        tx.commit()?;
        Ok(version == 2)
    }
    pub fn open(path: &Path) -> anyhow::Result<Self> {
        // Inspect versions read-only: an older database is never migrated or repaired.
        let probe = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
        let version = probe.pragma_query_value(None, "user_version", |r| r.get::<_, i64>(0))?;
        anyhow::ensure!(
            version != 2,
            "database schema 2 requires explicit migration; back up the database, then run agent-work-server migrate --database PATH"
        );
        anyhow::ensure!(version == 3, "unsupported database schema {version}");
        validate_feedback_schema(&probe)?;
        probe.query_row("SELECT COUNT(*) FROM tasks", [], |r| r.get::<_, i64>(0))?;
        drop(probe);
        Ok(Self {
            db: Arc::new(Mutex::new(connect(path)?)),
        })
    }
    pub(crate) fn request(
        &self,
        actor: Actor,
        method: String,
        path: String,
        query: Vec<(String, String)>,
        body: Value,
        key: Option<String>,
    ) -> Result<(u16, Value)> {
        let mut db = self.db.lock().map_err(|_| Error::internal())?;
        if method == "GET" {
            let tx = db.transaction_with_behavior(TransactionBehavior::Deferred)?;
            if path != "/v1/health" {
                match load(&tx, "sessions", &actor.session_id) {
                    Ok(session) if session["machine"] != actor.machine => {
                        return Err(Error::forbidden());
                    }
                    Ok(_) => {}
                    Err(e) if e.status == 404 => {}
                    Err(e) => return Err(e),
                }
            }
            let response = read(&tx, &actor, &path, &query, now())?;
            tx.commit()?;
            return Ok((200, response));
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
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let at = now();
        if path == "/v1/sessions" {
            if body.get("machine").and_then(Value::as_str) != Some(&actor.machine) {
                return Err(Error::forbidden());
            }
            match load(&tx, "sessions", &actor.session_id) {
                Ok(session) if session["machine"] != actor.machine => {
                    return Err(Error::forbidden());
                }
                Ok(_) => {}
                Err(e) if e.status == 404 => {}
                Err(e) => return Err(e),
            }
        } else {
            let session = load(&tx, "sessions", &actor.session_id).map_err(|e| {
                if e.status == 404 {
                    Error::forbidden()
                } else {
                    e
                }
            })?;
            if session["machine"] != actor.machine {
                return Err(Error::forbidden());
            }
        }
        let canonical = serde_json::to_string(&body)?;
        let cached=tx.query_row("SELECT method,path,body,status,response FROM idempotency WHERE session_id=?1 AND key=?2",params![actor.session_id,key],|r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?,r.get::<_,String>(2)?,r.get::<_,u16>(3)?,r.get::<_,String>(4)?))).optional()?;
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
        tx.commit()?;
        Ok((status, response))
    }
}
pub(crate) fn load(db: &Connection, table: &str, id: &str) -> Result<Value> {
    let body: String = db
        .query_row(
            &format!("SELECT body FROM {table} WHERE id=?1"),
            [id],
            |r| r.get(0),
        )
        .optional()?
        .ok_or_else(Error::not_found)?;
    let mut value: Value = serde_json::from_str(&body)?;
    if table == "tasks" {
        if value.get("resources").is_none() {
            value["resources"] = json!([]);
        }
        if value.get("stale_after_seconds").is_none() {
            value["stale_after_seconds"] = json!(1800);
        }
    }
    Ok(value)
}
pub(crate) fn all(db: &Connection, table: &str) -> Result<Vec<Value>> {
    let ids = db
        .prepare(&format!(
            "SELECT id FROM {table} ORDER BY json_extract(body,'$.created_at'),id"
        ))?
        .query_map([], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    ids.iter().map(|id| load(db, table, id)).collect()
}
pub(crate) fn save(db: &Connection, table: &str, v: &Value) -> Result<()> {
    let mut stored = v.clone();
    if table == "tasks" {
        stored
            .as_object_mut()
            .ok_or_else(Error::internal)?
            .remove("stale");
    }
    let body = serde_json::to_string(&stored)?;
    match table {
        "sessions" | "projects" => {
            db.execute(&format!("INSERT INTO {table}(id,body) VALUES(?1,?2) ON CONFLICT(id) DO UPDATE SET body=excluded.body"),params![v["id"].as_str(),body])?;
        }
        "tasks" => {
            db.execute("INSERT INTO tasks(id,project_id,body) VALUES(?1,?2,?3) ON CONFLICT(id) DO UPDATE SET body=excluded.body",params![v["id"].as_str(),v["project_id"].as_str(),body])?;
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
fn scope_conflict(code: &'static str, field: &str, held: &Value, holder: &Value) -> Error {
    Error {
        status: 409,
        code,
        message: format!(
            "Session {} holds {field} {held} on ticket {}. Inspect its progress and history. \
             For disjoint work, retry the same requesting ticket with revised --paths or --resources. \
             Otherwise wait for release.",
            holder["owner_session_id"], holder["id"]
        ),
        details: json!({
            "task_id": holder["id"], "owner_session_id": holder["owner_session_id"],
            field: held, "current_revision": holder["revision"]
        }),
    }
}
pub(crate) fn check_paths(db: &Connection, task: &Value) -> Result<()> {
    let project = task["project_id"].as_str().ok_or_else(Error::internal)?;
    for other in task_candidates(db, project, Some("working"), false)? {
        if other["id"] == task["id"] {
            continue;
        }
        for held in other["paths"].as_array().ok_or_else(Error::internal)? {
            for requested in task["paths"].as_array().ok_or_else(Error::internal)? {
                if overlap(
                    held.as_str().ok_or_else(Error::internal)?,
                    requested.as_str().ok_or_else(Error::internal)?,
                ) {
                    return Err(scope_conflict("path_conflict", "path", held, &other));
                }
            }
        }
        for held in other["resources"].as_array().ok_or_else(Error::internal)? {
            if task["resources"]
                .as_array()
                .ok_or_else(Error::internal)?
                .contains(held)
            {
                return Err(scope_conflict(
                    "resource_conflict",
                    "resource",
                    held,
                    &other,
                ));
            }
        }
    }
    Ok(())
}
fn list(v: Vec<Value>) -> Value {
    json!({"items":v,"next_after":null})
}
// Filter using the existing project index before loading/deserializing task bodies.
// Keep the historical ordering so conflict selection and full reads are stable.
fn task_candidates(
    db: &Connection,
    project: &str,
    status: Option<&str>,
    active: bool,
) -> Result<Vec<Value>> {
    let ids = db
        .prepare(
            "SELECT id FROM tasks WHERE project_id=?1
         AND (?2 IS NULL OR json_extract(body,'$.status')=?2)
         AND (NOT ?3 OR json_extract(body,'$.status') IN ('open','working'))
         ORDER BY json_extract(body,'$.created_at'),id",
        )?
        .query_map(params![project, status, active], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    ids.iter().map(|id| load(db, "tasks", id)).collect()
}
fn project_tasks(
    db: &Connection,
    project: &str,
    status: Option<&str>,
    active: bool,
    at: i64,
) -> Result<Vec<Value>> {
    load(db, "projects", project)?;
    if status.is_some_and(|s| !matches!(s, "open" | "working" | "done" | "cancelled")) {
        return Err(Error::invalid("Invalid status filter"));
    }
    task_candidates(db, project, status, active)?
        .into_iter()
        .map(|mut t| {
            prepare_task(&mut t, at)?;
            Ok(t)
        })
        .collect()
}

#[derive(Default, Serialize)]
struct SummaryCounts {
    open: i64,
    working: i64,
    done: i64,
    cancelled: i64,
    blocked: i64,
    stale: i64,
}

fn server_summary(db: &Connection, at: i64) -> Result<Value> {
    let mut totals = SummaryCounts::default();
    let mut by_project = BTreeMap::<String, SummaryCounts>::new();
    let mut counts = db.prepare(
        "SELECT project_id, json_extract(body, '$.status') AS status, COUNT(*)
         FROM tasks GROUP BY project_id, status",
    )?;
    let rows = counts.query_map([], |row| {
        Ok((
            row.get::<_, String>(0)?,
            row.get::<_, String>(1)?,
            row.get::<_, i64>(2)?,
        ))
    })?;
    for row in rows {
        let (project, status, count) = row?;
        for counts in [&mut totals, by_project.entry(project).or_default()] {
            let field = match status.as_str() {
                "open" => &mut counts.open,
                "working" => &mut counts.working,
                "done" => &mut counts.done,
                "cancelled" => &mut counts.cancelled,
                _ => return Err(Error::internal()),
            };
            *field += count;
        }
    }

    let mut claims = BTreeMap::<String, Vec<Value>>::new();
    let mut working = db.prepare(
        "SELECT id FROM tasks WHERE json_extract(body, '$.status') = 'working'
         ORDER BY json_extract(body, '$.created_at'), id",
    )?;
    for id in working.query_map([], |row| row.get::<_, String>(0))? {
        let mut task = load(db, "tasks", &id?)?;
        prepare_task(&mut task, at)?;
        let project = task["project_id"].as_str().ok_or_else(Error::internal)?;
        let project_counts = by_project.get_mut(project).ok_or_else(Error::internal)?;
        let blocked = i64::from(!task["blocker"].is_null());
        let stale = i64::from(task["stale"] == true);
        for counts in [&mut totals, project_counts] {
            counts.blocked += blocked;
            counts.stale += stale;
        }
        let owner = task["owner_session_id"]
            .as_str()
            .ok_or_else(Error::internal)?;
        claims.entry(owner.to_owned()).or_default().push(task);
    }

    let projects: Vec<_> = all(db, "projects")?
        .into_iter()
        .map(|project| {
            let counts = project["id"].as_str().and_then(|id| by_project.remove(id));
            json!({"project": project, "counts": counts.unwrap_or_default()})
        })
        .collect();
    let owners = claims
        .into_iter()
        .map(|(id, tasks)| {
            let session = load(db, "sessions", &id)?;
            Ok(json!({"session": session, "tasks": tasks}))
        })
        .collect::<Result<Vec<_>>>()?;
    Ok(json!({"as_of": stamp(at), "totals": totals, "projects": projects, "owners": owners}))
}

fn registered_session(db: &Connection, actor: &Actor) -> Result<Value> {
    load(db, "sessions", &actor.session_id).map_err(|e| {
        if e.status == 404 {
            Error::forbidden()
        } else {
            e
        }
    })
}

fn read(
    db: &Connection,
    actor: &Actor,
    path: &str,
    q: &[(String, String)],
    at: i64,
) -> Result<Value> {
    let parts = path.trim_start_matches('/').split('/').collect::<Vec<_>>();
    if parts.get(1) == Some(&"feedback") {
        registered_session(db, actor)?;
        return crate::feedback::read(db, &parts, q);
    }
    let query = |key: &str| q.iter().find(|(k, _)| k == key).map(|(_, v)| v.as_str());
    match parts.as_slice() {
        ["v1", "health"] => {
            db.query_row("SELECT COUNT(*) FROM tasks", [], |r| r.get::<_, i64>(0))?;
            Ok(json!({"status":"ok","api_version":1}))
        }
        ["v1", "summary"] => {
            registered_session(db, actor)?;
            server_summary(db, at)
        }
        ["v1", "sessions", "me"] => load(db, "sessions", &actor.session_id),
        ["v1", "projects"] => Ok(list(all(db, "projects")?)),
        ["v1", "projects", "resolve"] => {
            let machine = query("machine")
                .filter(|s| !s.trim().is_empty())
                .ok_or_else(|| Error::invalid("machine is required"))?;
            let path = absolute(query("path").ok_or_else(|| Error::invalid("path is required"))?)?;
            let id: String = db
                .query_row(
                    "SELECT project_id FROM mappings WHERE machine=?1 AND checkout_path=?2",
                    params![machine, path],
                    |r| r.get(0),
                )
                .optional()?
                .ok_or_else(|| {
                    let mut e = Error::not_found();
                    e.message = "This checkout isn't mapped to a project. Run project list to find the ID, then run project map --project ID or pass --project ID".into();
                    e.details = json!({"machine":machine,"path":path});
                    e
                })?;
            load(db, "projects", &id)
        }
        ["v1", "projects", p] => load(db, "projects", p),
        ["v1", "tasks", id] => {
            let mut task = load(db, "tasks", id)?;
            prepare_task(&mut task, at)?;
            Ok(task)
        }
        ["v1", "projects", p, "mappings"] => {
            load(db, "projects", p)?;
            let items=db.prepare("SELECT machine,checkout_path,created_by FROM mappings WHERE project_id=?1 ORDER BY machine,checkout_path")?.query_map([p],|r|Ok(json!({"project_id":p,"machine":r.get::<_,String>(0)?,"checkout_path":r.get::<_,String>(1)?,"created_by":r.get::<_,String>(2)?})))?.collect::<rusqlite::Result<Vec<_>>>()?;
            Ok(list(items))
        }
        ["v1", "projects", p, "tasks"] => {
            Ok(list(project_tasks(db, p, query("status"), false, at)?))
        }
        ["v1", "projects", p, "context" | "status"] => {
            let session = registered_session(db, actor)?;
            let active = match query("view") {
                None | Some("all") => false,
                Some("active") => true,
                _ => return Err(Error::invalid("Invalid context view; use all or active")),
            };
            let tasks = project_tasks(db, p, None, active, at)?;
            let mut ids = BTreeSet::from([actor.session_id.clone()]);
            ids.extend(
                tasks
                    .iter()
                    .filter_map(|t| t["owner_session_id"].as_str().map(str::to_owned)),
            );
            let sessions = ids
                .iter()
                .map(|id| load(db, "sessions", id))
                .collect::<Result<Vec<_>>>()?;
            let latest = db.query_row(
                "SELECT COALESCE(MAX(id),0) FROM events WHERE project_id=?1",
                [p],
                |r| r.get::<_, i64>(0),
            )?;
            let mut result = json!({"project":load(db,"projects",p)?,"session":session,"tasks":tasks,"sessions":sessions,"latest_event_id":latest});
            if active {
                result["view"] = json!("active");
            }
            Ok(result)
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

fn validate_feedback_schema(db: &Connection) -> anyhow::Result<()> {
    for sql in [
        "SELECT seq,id,created_by,source_project_id,duplicate_of,implementation_task_id,body FROM feedback LIMIT 0",
        "SELECT id,feedback_id,author_session_id,text,created_at FROM feedback_comments LIMIT 0",
        "SELECT feedback_id,session_id,created_at FROM feedback_votes LIMIT 0",
    ] {
        db.prepare(sql)?;
    }
    Ok(())
}
