use crate::{Error, Result, auth::Actor, model::*, store::*};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};

fn action_event(
    db: &Connection,
    actor: &Actor,
    object: &Value,
    kind: &str,
    input: &Value,
    at: i64,
) -> Result<()> {
    let mut data = input.clone();
    data.as_object_mut()
        .ok_or_else(Error::internal)?
        .remove("expected_revision");
    if let Some(revision) = object.get("revision") {
        data["revision"] = revision.clone();
    }
    let project = if kind.starts_with("project.") {
        object["id"].as_str()
    } else {
        object["project_id"].as_str()
    };
    let task = if kind.starts_with("task.") {
        object["id"].as_str()
    } else {
        None
    };
    if let Some(id) = project {
        data["project_id"] = json!(id);
    }
    if let Some(id) = task {
        data["task_id"] = json!(id);
    }
    event(db, project, task, &actor.session_id, kind, &data, at)
}
pub(crate) fn mutate(
    db: &Connection,
    actor: &Actor,
    path: &str,
    b: &Value,
    at: i64,
) -> Result<(u16, Value)> {
    let parts = path.trim_start_matches('/').split('/').collect::<Vec<_>>();
    match parts.as_slice() {
        ["v1", "sessions"] => {
            fields(b, &["provider", "machine", "native_chat_id"])?;
            let mut session = json!({"id":actor.session_id,"provider":string(b,"provider")?,"machine":string(b,"machine")?,"native_chat_id":optional_text(b,"native_chat_id",true)?.unwrap_or(Value::Null),"created_at":stamp(at)});
            match load(db, "sessions", &actor.session_id) {
                Ok(old) => {
                    session["created_at"] = old["created_at"].clone();
                    if old != session {
                        return Err(Error::conflict(
                            "invalid_state",
                            "Session metadata is immutable",
                        ));
                    }
                    return Ok((200, old));
                }
                Err(e) if e.status == 404 => {}
                Err(e) => return Err(e),
            }
            save(db, "sessions", &session)?;
            let mut data = b.clone();
            data["session_id"] = json!(actor.session_id);
            event(
                db,
                None,
                None,
                &actor.session_id,
                "session.registered",
                &data,
                at,
            )?;
            Ok((201, session))
        }
        ["v1", "projects"] => {
            fields(b, &["name"])?;
            let p = json!({"id":id(),"name":string(b,"name")?,"revision":1,"created_at":stamp(at)});
            save(db, "projects", &p)?;
            action_event(db, actor, &p, "project.created", b, at)?;
            Ok((201, p))
        }
        ["v1", "projects", project, "mappings"] => {
            fields(b, &["expected_revision", "machine", "checkout_path"])?;
            let machine = string(b, "machine")?;
            let path = absolute(&string(b, "checkout_path")?)?;
            let mut p = load(db, "projects", project)?;
            revision(&p, b)?;
            if load(db, "sessions", &actor.session_id)?["machine"] != machine {
                return Err(Error::forbidden());
            }
            let existing = db
                .query_row(
                    "SELECT project_id FROM mappings WHERE machine=?1 AND checkout_path=?2",
                    params![machine, path],
                    |r| r.get::<_, String>(0),
                )
                .optional()?;
            if let Some(existing) = existing.filter(|id| id != project) {
                let mut e = Error::conflict(
                    "path_conflict",
                    "Checkout mapping belongs to another project",
                );
                e.details = json!({"project_id":existing,"path":path});
                return Err(e);
            }
            db.execute("INSERT OR IGNORE INTO mappings(machine,checkout_path,project_id,created_by) VALUES(?1,?2,?3,?4)",params![machine,path,project,actor.session_id])?;
            bump(&mut p);
            save(db, "projects", &p)?;
            action_event(db, actor, &p, "project.mapped", b, at)?;
            Ok((200, p))
        }
        ["v1", "projects", project, "tasks"] => {
            fields(
                b,
                &[
                    "title",
                    "description",
                    "paths",
                    "resources",
                    "stale_after_seconds",
                    "workspace",
                ],
            )?;
            let title = string(b, "title")?;
            let description = optional_text(b, "description", false)?.unwrap_or(json!(""));
            let paths = paths(b)?;
            let resources = resources(b)?;
            let stale_after_seconds = stale_after_seconds(b)?;
            let workspace = optional_text(b, "workspace", false)?.unwrap_or(Value::Null);
            load(db, "projects", project)?;
            let task = json!({"id":id(),"project_id":project,"title":title,"description":description,"paths":paths,"resources":resources,"stale_after_seconds":stale_after_seconds,"status":"open","owner_session_id":null,"owner_last_seen_at":null,"stale":false,"workspace":workspace,"summary":"","blocker":null,"revision":1,"created_at":stamp(at),"updated_at":stamp(at)});
            save(db, "tasks", &task)?;
            action_event(db, actor, &task, "task.created", b, at)?;
            Ok((201, task))
        }
        ["v1", "tasks", task, action] => task_action(db, actor, task, action, b, at),
        _ => Err(Error::not_found()),
    }
}
fn task_action(
    db: &Connection,
    actor: &Actor,
    id: &str,
    action: &str,
    b: &Value,
    at: i64,
) -> Result<(u16, Value)> {
    let allowed: &[&str] = match action {
        "claim" => &[
            "expected_revision",
            "workspace",
            "stale_after_seconds",
            "paths",
            "resources",
        ],
        "checkpoint" => &[
            "expected_revision",
            "summary",
            "blocker",
            "workspace",
            "stale_after_seconds",
            "paths",
            "resources",
        ],
        "release" | "cancel" => &["expected_revision", "reason"],
        "complete" => &["expected_revision", "summary"],
        "takeover" => &["expected_revision", "reason", "workspace"],
        _ => return Err(Error::not_found()),
    };
    fields(b, allowed)?;
    let summary = if matches!(action, "checkpoint" | "complete") {
        Some(string(b, "summary")?)
    } else {
        None
    };
    let reason = if matches!(action, "release" | "takeover" | "cancel") {
        Some(string(b, "reason")?)
    } else {
        None
    };
    let workspace = optional_text(b, "workspace", false)?;
    let blocker = optional_text(b, "blocker", true)?;
    let window = b
        .get("stale_after_seconds")
        .map(|_| stale_after_seconds(b))
        .transpose()?;
    let mut task = load(db, "tasks", id)?;
    revision(&task, b)?;
    freshness(&mut task, at)?;
    let working = task["status"] == "working";
    if matches!(action, "claim" | "cancel") {
        if task["status"] != "open" || !task["owner_session_id"].is_null() {
            return Err(Error::conflict(
                "invalid_state",
                "This action requires an open unowned task",
            ));
        }
    } else if !working {
        return Err(Error::conflict(
            "invalid_state",
            "This action requires a working task",
        ));
    }
    if matches!(action, "checkpoint" | "release" | "complete")
        && task["owner_session_id"] != actor.session_id
    {
        return Err(Error::forbidden());
    }
    let mut event_input = b.clone();
    if b.get("paths").is_some() {
        task["paths"] = paths(b)?;
        event_input["paths"] = task["paths"].clone();
    }
    if b.get("resources").is_some() {
        task["resources"] = resources(b)?;
        event_input["resources"] = task["resources"].clone();
    }
    if action == "claim" || b.get("paths").is_some() || b.get("resources").is_some() {
        check_paths(db, &task)?;
    }
    match action {
        "claim" => {
            task["status"] = json!("working");
            task["owner_session_id"] = json!(actor.session_id);
            task["owner_last_seen_at"] = json!(stamp(at));
            if let Some(w) = workspace {
                task["workspace"] = w;
            }
        }
        "checkpoint" => {
            task["summary"] = json!(summary.unwrap());
            task["owner_last_seen_at"] = json!(stamp(at));
            if let Some(blocker) = blocker {
                task["blocker"] = blocker;
            }
            if let Some(w) = workspace {
                task["workspace"] = w;
            }
        }
        "release" => {
            task["status"] = json!("open");
            task["summary"] = json!(reason.unwrap());
            for key in [
                "owner_session_id",
                "owner_last_seen_at",
                "workspace",
                "blocker",
            ] {
                task[key] = Value::Null;
            }
        }
        "cancel" => {
            task["status"] = json!("cancelled");
            task["summary"] = json!(reason.unwrap());
        }
        "complete" => {
            task["status"] = json!("done");
            task["summary"] = json!(summary.unwrap());
            task["blocker"] = Value::Null;
            task["owner_last_seen_at"] = json!(stamp(at));
        }
        "takeover" => {
            if task["owner_session_id"] == actor.session_id {
                return Err(Error::conflict(
                    "ownership_conflict",
                    "Takeover requires a different session",
                ));
            }
            if task["stale"] != true {
                return Err(Error::conflict(
                    "not_stale",
                    "The current owner is still active",
                ));
            }
            event_input["previous_owner_session_id"] = task["owner_session_id"].clone();
            task["owner_session_id"] = json!(actor.session_id);
            task["owner_last_seen_at"] = json!(stamp(at));
            task["workspace"] = workspace.unwrap_or(Value::Null);
            task["summary"] = json!("");
            task["blocker"] = Value::Null;
        }
        _ => return Err(Error::not_found()),
    }
    if let Some(window) = window {
        task["stale_after_seconds"] = json!(window);
    }
    task["updated_at"] = json!(stamp(at));
    bump(&mut task);
    freshness(&mut task, at)?;
    save(db, "tasks", &task)?;
    let kind = match action {
        "claim" => "task.claimed",
        "checkpoint" => "task.checkpointed",
        "release" => "task.released",
        "cancel" => "task.cancelled",
        "complete" => "task.completed",
        "takeover" => "task.taken_over",
        _ => return Err(Error::not_found()),
    };
    action_event(db, actor, &task, kind, &event_input, at)?;
    Ok((200, task))
}
