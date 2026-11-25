use crate::{Error, Result, Token, model::*, store::*};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::collections::{HashMap, HashSet};

fn actor_event(
    db: &Connection,
    actor: &Token,
    object: &Value,
    kind: &str,
    body: &Value,
    at: i64,
) -> Result<()> {
    let mut data = body.clone();
    data["revision"] = object["revision"].clone();
    data["id"] = object["id"].clone();
    if kind.starts_with("task.") {
        data["lease_id"] = object["lease"]["id"].clone();
        data["owner_session_id"] = object["owner_session_id"].clone();
        data["stage"] = object["stage"].clone();
    }
    event(
        db,
        object["project_id"].as_str().or_else(|| {
            if kind.starts_with("project.") {
                object["id"].as_str()
            } else {
                None
            }
        }),
        if kind.starts_with("task.") {
            object["id"].as_str()
        } else {
            None
        },
        &actor.session_id,
        kind,
        &data,
        at,
    )
}
fn no_blocks(t: &Value) -> Result<()> {
    if t["recovery_required"] == true {
        return Err(Error::conflict(
            "recovery_required",
            "Coordinator recovery is required",
        ));
    }
    if t["blockers"].as_array().is_none_or(|a| !a.is_empty()) {
        return Err(Error::conflict("invalid_state", "Task has blockers"));
    }
    Ok(())
}
fn stage(t: &Value, allowed: &[&str]) -> Result<()> {
    if !allowed.contains(&t["stage"].as_str().unwrap_or("")) {
        return Err(Error::conflict(
            "invalid_state",
            "Action is not valid at this delivery stage",
        ));
    }
    Ok(())
}
fn lease(t: &Value, actor: &Token, b: &Value) -> Result<()> {
    let requested = string(b, "lease_id")?;
    if t["recovery_required"] == true {
        return Err(Error::conflict(
            "recovery_required",
            "Lease expired; coordinator recovery is required",
        ));
    }
    if t["lease"].is_null()
        || t["lease"]["session_id"] != actor.session_id
        || t["lease"]["id"] != requested
    {
        return Err(Error::conflict(
            "ownership_conflict",
            "A live matching lease is required",
        ));
    }
    Ok(())
}
fn new_lease(t: &mut Value, actor: &str, kind: &str, at: i64) {
    t["lease"] = json!({"id":id(),"session_id":actor,"kind":kind,"expires_at":stamp(at+1800)});
}
fn renew(t: &mut Value, at: i64) {
    t["lease"]["expires_at"] = json!(stamp(at + 1800));
}
fn workspace(db: &Connection, t: &Value, b: &Value, target: &str) -> Result<Value> {
    let w = b
        .get("workspace")
        .ok_or_else(|| Error::invalid("workspace is required"))?;
    fields(
        w,
        &["machine", "path", "branch", "base_commit", "current_commit"],
    )?;
    let machine = string(w, "machine")?;
    if load(db, "sessions", target)?["machine"] != machine {
        return Err(Error::forbidden());
    }
    let path = absolute(&string(w, "path")?)?;
    for other in all(db, "tasks")? {
        if other["id"] != t["id"]
            && !terminal(&other)
            && other["workspace"]["machine"] == machine
            && other["workspace"]["path"] == path
        {
            let mut e = Error::conflict("resource_conflict", "Workspace is held by another task");
            e.details = json!({"task_id":other["id"],"owner_session_id":other["owner_session_id"],"resource":{"kind":"workspace","machine":machine,"value":path}});
            return Err(e);
        }
    }
    Ok(
        json!({"machine":machine,"path":path,"branch":string(w,"branch")?,"base_commit":oid(w,"base_commit")?,"current_commit":oid(w,"current_commit")?}),
    )
}
fn dependencies(db: &Connection, t: &Value, values: Value) -> Result<Value> {
    let mut seen = HashSet::new();
    let target = t["id"].as_str().ok_or_else(Error::internal)?;
    for d in values.as_array().ok_or_else(Error::internal)? {
        let dep = d.as_str().ok_or_else(Error::internal)?;
        if !seen.insert(dep) {
            return Err(Error::invalid("Duplicate dependency"));
        }
        if dep == target {
            return Err(Error::conflict(
                "dependency_cycle",
                "Task cannot depend on itself",
            ));
        }
        let mut stack = vec![dep.to_owned()];
        let mut visited = HashSet::new();
        while let Some(next) = stack.pop() {
            if next == target {
                return Err(Error::conflict(
                    "dependency_cycle",
                    "Dependencies would form a cycle",
                ));
            }
            if !visited.insert(next.clone()) {
                continue;
            }
            let other = load(db, "tasks", &next)?;
            if other["project_id"] != t["project_id"] {
                return Err(Error::invalid(
                    "Dependencies must belong to the same project",
                ));
            }
            stack.extend(
                other["dependencies"]
                    .as_array()
                    .ok_or_else(Error::internal)?
                    .iter()
                    .map(|v| v.as_str().unwrap_or("").to_owned()),
            );
        }
    }
    Ok(values)
}
fn make_task(project: &str, plan: &str, b: &Value, at: i64) -> Result<Value> {
    let priority = match b.get("priority") {
        None => 0,
        Some(v) => v
            .as_i64()
            .ok_or_else(|| Error::invalid("priority must be an integer"))?,
    };
    Ok(
        json!({"id":id(),"project_id":project,"plan_id":plan,"title":string(b,"title")?,"purpose":string(b,"purpose")?,"acceptance_criteria":strings(b,"acceptance_criteria",true)?,"declared_scope":string(b,"declared_scope")?,"priority":priority,"dependencies":strings(b,"dependencies",false)?,"resources":resources(b)?,"stage":"proposed","revision":1,"owner_session_id":null,"lease":null,"recovery_required":false,"blockers":[],"workspace":null,"handoff":null,"submission":null,"review":null,"completion":null,"created_at":stamp(at)}),
    )
}
fn exact_review(t: &Value, commit: &str) -> Result<()> {
    if t["submission"]["commit"] != commit || t["workspace"]["current_commit"] != commit {
        return Err(Error::conflict(
            "invalid_state",
            "Commit does not match the submitted/current commit",
        ));
    }
    if t["submission"]["commit"] != commit
        || t["workspace"]["current_commit"] != commit
        || t["review"]["commit"] != commit
        || t["review"]["decision"] != "approved"
        || t["review"]["reviewer_session_id"] == t["owner_session_id"]
        || t["review"]["reviewer_session_id"] == t["submission"]["submitted_by"]
    {
        return Err(Error::conflict(
            "review_required",
            "Independent approval for the exact submitted commit is required",
        ));
    }
    Ok(())
}
pub(crate) fn mutate(
    db: &Connection,
    actor: &Token,
    path: &str,
    b: &Value,
    at: i64,
) -> Result<(u16, Value)> {
    let parts = path.trim_start_matches('/').split('/').collect::<Vec<_>>();
    match parts.as_slice() {
        ["v1", "sessions"] => {
            fields(b, &["provider", "machine", "native_chat_id"])?;
            let chat = match b.get("native_chat_id") {
                None | Some(Value::Null) => Value::Null,
                Some(_) => json!(string(b, "native_chat_id")?),
            };
            let mut s = json!({"id":actor.session_id,"provider":string(b,"provider")?,"machine":string(b,"machine")?,"native_chat_id":chat,"created_at":stamp(at)});
            if let Ok(old) = load(db, "sessions", &actor.session_id) {
                s["created_at"] = old["created_at"].clone();
                if s != old {
                    return Err(Error::conflict(
                        "ownership_conflict",
                        "Session metadata is immutable",
                    ));
                }
                return Ok((200, old));
            }
            save(db, "sessions", &s)?;
            event(
                db,
                None,
                None,
                &actor.session_id,
                "session.registered",
                b,
                at,
            )?;
            Ok((201, s))
        }
        ["v1", "projects"] => {
            fields(b, &["name"])?;
            if !actor.coordinator {
                return Err(Error::forbidden());
            }
            let p = json!({"id":id(),"name":string(b,"name")?,"coordinator_session_id":actor.session_id,"revision":1,"created_at":stamp(at)});
            save(db, "projects", &p)?;
            actor_event(db, actor, &p, "project.created", b, at)?;
            Ok((201, p))
        }
        ["v1", "projects", project, "mappings"] => {
            fields(b, &["expected_revision", "machine", "checkout_path"])?;
            let mut p = load(db, "projects", project)?;
            revision(&p, b)?;
            let machine = string(b, "machine")?;
            if load(db, "sessions", &actor.session_id)?["machine"] != machine {
                return Err(Error::forbidden());
            }
            let path = absolute(&string(b, "checkout_path")?)?;
            let existing = db
                .query_row(
                    "SELECT project_id FROM mappings WHERE machine=?1 AND checkout_path=?2",
                    params![machine, path],
                    |r| r.get::<_, String>(0),
                )
                .optional()?;
            if existing.is_some_and(|id| id != *project) {
                return Err(Error::conflict(
                    "resource_conflict",
                    "Checkout mapping belongs to another project",
                ));
            }
            db.execute("INSERT OR IGNORE INTO mappings(machine,checkout_path,project_id,created_by) VALUES(?1,?2,?3,?4)",params![machine,path,project,actor.session_id])?;
            bump(&mut p);
            save(db, "projects", &p)?;
            actor_event(db, actor, &p, "project.mapped", b, at)?;
            Ok((200, p))
        }
        ["v1", "projects", project, "plans"] => {
            fields(b, &["title", "scope", "acceptance_criteria", "tasks"])?;
            load(db, "projects", project)?;
            let plan_id = id();
            let input = b["tasks"]
                .as_array()
                .filter(|a| !a.is_empty())
                .ok_or_else(|| Error::invalid("tasks must be a nonempty array"))?;
            let mut tasks = vec![];
            let mut keys = HashMap::new();
            for task in input {
                fields(
                    task,
                    &[
                        "key",
                        "title",
                        "purpose",
                        "acceptance_criteria",
                        "declared_scope",
                        "priority",
                        "dependencies",
                        "resources",
                    ],
                )?;
                let key = string(task, "key")?;
                let t = make_task(project, &plan_id, task, at)?;
                if keys.insert(key, t["id"].clone()).is_some() {
                    return Err(Error::invalid("Duplicate task key"));
                }
                tasks.push(t);
            }
            for t in &mut tasks {
                let mut seen = HashSet::new();
                let deps = t["dependencies"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .map(|d| {
                        let key = d.as_str().unwrap();
                        if !seen.insert(key.to_owned()) {
                            return Err(Error::invalid("Duplicate dependency"));
                        }
                        keys.get(key)
                            .cloned()
                            .ok_or_else(|| Error::invalid("Unknown dependency key"))
                    })
                    .collect::<Result<Vec<_>>>()?;
                t["dependencies"] = json!(deps);
            }
            // Walk the proposed graph before any rows are inserted.
            for t in &tasks {
                let mut stack = t["dependencies"].as_array().unwrap().clone();
                let mut seen = HashSet::new();
                while let Some(next) = stack.pop() {
                    if next == t["id"] {
                        return Err(Error::conflict(
                            "dependency_cycle",
                            "Dependencies form a cycle",
                        ));
                    }
                    if !seen.insert(next.as_str().unwrap().to_owned()) {
                        continue;
                    }
                    let other = tasks
                        .iter()
                        .find(|v| v["id"] == next)
                        .ok_or_else(Error::internal)?;
                    stack.extend(other["dependencies"].as_array().unwrap().clone());
                }
            }
            let p = json!({"id":plan_id,"project_id":project,"title":string(b,"title")?,"scope":string(b,"scope")?,"acceptance_criteria":strings(b,"acceptance_criteria",true)?,"status":"proposed","revision":1,"created_by":actor.session_id,"approval":null,"task_ids":tasks.iter().map(|t|t["id"].clone()).collect::<Vec<_>>(),"created_at":stamp(at)});
            save(db, "plans", &p)?;
            for t in tasks {
                save(db, "tasks", &t)?;
                actor_event(db, actor, &t, "task.proposed", &t, at)?;
            }
            actor_event(db, actor, &p, "plan.proposed", b, at)?;
            Ok((201, p))
        }
        ["v1", "plans", plan, "approve"] => {
            fields(b, &["expected_revision", "message_ref"])?;
            let mut p = load(db, "plans", plan)?;
            coordinator(db, actor, p["project_id"].as_str().unwrap())?;
            revision(&p, b)?;
            if p["status"] != "proposed" {
                return Err(Error::conflict("invalid_state", "Plan is already approved"));
            }
            p["approval"] = json!({"session_id":actor.session_id,"message_ref":string(b,"message_ref")?,"approved_at":stamp(at)});
            p["status"] = json!("approved");
            bump(&mut p);
            for tid in p["task_ids"].as_array().unwrap() {
                let mut t = load(db, "tasks", tid.as_str().unwrap())?;
                if t["stage"] == "proposed" {
                    t["stage"] = json!("ready");
                    bump(&mut t);
                    save(db, "tasks", &t)?;
                    actor_event(db, actor, &t, "task.approved", &json!({"plan_id":plan}), at)?;
                }
            }
            save(db, "plans", &p)?;
            actor_event(db, actor, &p, "plan.approved", b, at)?;
            Ok((200, p))
        }
        ["v1", "plans", plan, "tasks"] => {
            fields(
                b,
                &[
                    "expected_revision",
                    "scope_basis",
                    "title",
                    "purpose",
                    "acceptance_criteria",
                    "declared_scope",
                    "priority",
                    "dependencies",
                    "resources",
                ],
            )?;
            let mut p = load(db, "plans", plan)?;
            coordinator(db, actor, p["project_id"].as_str().unwrap())?;
            revision(&p, b)?;
            if p["status"] != "approved" {
                return Err(Error::conflict(
                    "unapproved_scope",
                    "Subdivision requires an approved plan",
                ));
            }
            string(b, "scope_basis")?;
            let mut t = make_task(p["project_id"].as_str().unwrap(), plan, b, at)?;
            t["dependencies"] = dependencies(db, &t, t["dependencies"].clone())?;
            t["stage"] = json!("ready");
            p["task_ids"].as_array_mut().unwrap().push(t["id"].clone());
            bump(&mut p);
            save(db, "tasks", &t)?;
            save(db, "plans", &p)?;
            actor_event(db, actor, &t, "task.subdivided", b, at)?;
            actor_event(
                db,
                actor,
                &p,
                "plan.subdivided",
                &json!({"task_id":t["id"],"scope_basis":b["scope_basis"]}),
                at,
            )?;
            Ok((201, t))
        }
        ["v1", "tasks", task, action] => task_action(db, actor, task, action, b, at),
        ["v1", "tasks", task, "review", action] => {
            task_action(db, actor, task, &format!("review/{action}"), b, at)
        }
        _ => Err(Error::not_found()),
    }
}
fn task_action(
    db: &Connection,
    actor: &Token,
    task: &str,
    action: &str,
    b: &Value,
    at: i64,
) -> Result<(u16, Value)> {
    let allowed: &[&str] = match action {
        "claim" => &["workspace"],
        "renew" => &["lease_id"],
        "checkpoint" => &[
            "lease_id",
            "summary",
            "decisions",
            "next_steps",
            "evidence",
            "current_commit",
        ],
        "handoff" => &["lease_id", "summary", "decisions", "next_steps", "evidence"],
        "block" => &["lease_id", "reason"],
        "unblock" => &["lease_id", "blocker_id", "reason"],
        "dependencies" => &["dependencies", "reason"],
        "comment" => &["message", "reply_to_event_id"],
        "submit" => &["lease_id", "commit", "evidence"],
        "review/claim" => &["commit"],
        "review/decide" => &["lease_id", "commit", "decision", "summary", "evidence"],
        "integrate" => &["commit", "validation_evidence", "authorization_ref"],
        "complete" => &[
            "lease_id",
            "reviewed_commit",
            "resulting_commit",
            "evidence",
        ],
        "cancel" => &["reason", "inspection_evidence"],
        "recover" => &[
            "action",
            "reason",
            "inspection_evidence",
            "target_session_id",
            "workspace",
        ],
        _ => return Err(Error::not_found()),
    };
    let mut names = allowed.to_vec();
    names.push("expected_revision");
    fields(b, &names)?;
    let mut t = load(db, "tasks", task)?;
    let project = t["project_id"].as_str().unwrap().to_owned();
    // Privileged endpoints check role before disclosing changing object revision.
    if ["dependencies", "integrate", "complete", "cancel", "recover"].contains(&action) {
        coordinator(db, actor, &project)?;
    }
    revision(&t, b)?;
    if terminal(&t) && action != "comment" {
        return Err(Error::conflict(
            "invalid_state",
            "Terminal tasks are immutable",
        ));
    }
    match action {
        "claim" => {
            stage(&t, &["ready"])?;
            no_blocks(&t)?;
            deps_done(db, &t)?;
            if load(db, "plans", t["plan_id"].as_str().unwrap())?["status"] != "approved" {
                return Err(Error::conflict("unapproved_scope", "Plan is not approved"));
            }
            if !t["lease"].is_null() || !t["owner_session_id"].is_null() {
                return Err(Error::conflict(
                    "ownership_conflict",
                    "Task already has an owner",
                ));
            }
            let w = workspace(db, &t, b, &actor.session_id)?;
            reserve(db, &t)?;
            t["workspace"] = w;
            t["owner_session_id"] = json!(actor.session_id);
            t["stage"] = json!("working");
            new_lease(&mut t, &actor.session_id, "implementation", at);
        }
        "renew" => {
            lease(&t, actor, b)?;
            renew(&mut t, at);
        }
        "checkpoint" | "handoff" => {
            lease(&t, actor, b)?;
            if action == "checkpoint" {
                let commit = oid(b, "current_commit")?;
                if t["lease"]["kind"] != "implementation" && t["submission"]["commit"] != commit {
                    return Err(Error::conflict(
                        "review_required",
                        "Review and integration checkpoints must retain the submitted commit",
                    ));
                }
                t["workspace"]["current_commit"] = json!(commit);
            }
            t["handoff"] = json!({"summary":string(b,"summary")?,"decisions":strings(b,"decisions",false)?,"next_steps":strings(b,"next_steps",false)?,"evidence":strings(b,"evidence",false)?,"updated_at":stamp(at),"session_id":actor.session_id});
            renew(&mut t, at);
        }
        "block" | "unblock" => {
            if coordinator(db, actor, &project).is_err() {
                lease(&t, actor, b)?;
            }
            let reason = string(b, "reason")?;
            if action == "block" {
                t["blockers"].as_array_mut().unwrap().push(json!({"id":id(),"reason":reason,"created_by":actor.session_id,"created_at":stamp(at)}));
            } else {
                let block = string(b, "blocker_id")?;
                let blockers = t["blockers"].as_array_mut().unwrap();
                let index = blockers
                    .iter()
                    .position(|v| v["id"] == block)
                    .ok_or_else(Error::not_found)?;
                blockers.remove(index);
            }
        }
        "dependencies" => {
            string(b, "reason")?;
            stage(&t, &["proposed", "ready"])?;
            let holds: bool = db.query_row(
                "SELECT EXISTS(SELECT 1 FROM reservations WHERE task_id=?1)",
                [task],
                |r| r.get(0),
            )?;
            if !t["owner_session_id"].is_null()
                || !t["lease"].is_null()
                || holds
                || t["recovery_required"] == true
            {
                return Err(Error::conflict(
                    "ownership_conflict",
                    "Dependencies require unowned work without holds",
                ));
            }
            t["dependencies"] = dependencies(db, &t, strings(b, "dependencies", false)?)?;
        }
        "comment" => {
            string(b, "message")?;
            if let Some(reply) = b.get("reply_to_event_id").filter(|v| !v.is_null()) {
                let reply = reply.as_i64().filter(|v| *v > 0).ok_or_else(|| {
                    Error::invalid("reply_to_event_id must be a positive event ID")
                })?;
                let exists: bool = db.query_row(
                    "SELECT EXISTS(SELECT 1 FROM events WHERE id=?1 AND task_id=?2)",
                    params![reply, task],
                    |r| r.get(0),
                )?;
                if !exists {
                    return Err(Error::invalid("Reply must reference an event in this task"));
                }
            }
        }
        "submit" => {
            lease(&t, actor, b)?;
            stage(&t, &["working"])?;
            no_blocks(&t)?;
            deps_done(db, &t)?;
            if t["owner_session_id"] != actor.session_id || t["lease"]["kind"] != "implementation" {
                return Err(Error::forbidden());
            }
            let commit = oid(b, "commit")?;
            if t["workspace"]["current_commit"] != commit {
                return Err(Error::conflict(
                    "invalid_state",
                    "Checkpoint the submitted commit first",
                ));
            }
            t["submission"] = json!({"commit":commit,"submitted_by":actor.session_id,"evidence":strings(b,"evidence",true)?,"submitted_at":stamp(at)});
            t["review"] = Value::Null;
            t["lease"] = Value::Null;
            t["stage"] = json!("review");
        }
        "review/claim" => {
            stage(&t, &["review"])?;
            no_blocks(&t)?;
            let commit = oid(b, "commit")?;
            if t["submission"]["commit"] != commit {
                return Err(Error::conflict(
                    "invalid_state",
                    "Review must match the submitted commit",
                ));
            }
            if t["owner_session_id"] == actor.session_id
                || t["submission"]["submitted_by"] == actor.session_id
            {
                return Err(Error::forbidden());
            }
            if !t["lease"].is_null() {
                return Err(Error::conflict(
                    "ownership_conflict",
                    "Review already has a lease",
                ));
            }
            new_lease(&mut t, &actor.session_id, "review", at);
        }
        "review/decide" => {
            lease(&t, actor, b)?;
            stage(&t, &["review"])?;
            no_blocks(&t)?;
            let commit = oid(b, "commit")?;
            if t["lease"]["kind"] != "review"
                || t["owner_session_id"] == actor.session_id
                || t["submission"]["submitted_by"] == actor.session_id
            {
                return Err(Error::forbidden());
            }
            if t["submission"]["commit"] != commit || t["workspace"]["current_commit"] != commit {
                return Err(Error::conflict(
                    "invalid_state",
                    "Review must match the submitted commit",
                ));
            }
            let decision = string(b, "decision")?;
            if decision != "approved" && decision != "changes_requested" {
                return Err(Error::invalid("Unknown review decision"));
            }
            t["review"] = json!({"commit":commit,"reviewer_session_id":actor.session_id,"decision":decision,"summary":string(b,"summary")?,"evidence":strings(b,"evidence",true)?,"reviewed_at":stamp(at)});
            t["lease"] = Value::Null;
            if decision == "approved" {
                t["stage"] = json!("ready_to_merge");
            } else {
                t["stage"] = json!("ready");
                t["owner_session_id"] = Value::Null;
                release(db, &t)?;
            }
        }
        "integrate" => {
            stage(&t, &["ready_to_merge"])?;
            no_blocks(&t)?;
            deps_done(db, &t)?;
            let commit = oid(b, "commit")?;
            exact_review(&t, &commit)?;
            strings(b, "validation_evidence", true)?;
            string(b, "authorization_ref")?;
            if let Some(other) = db
                .query_row(
                    "SELECT task_id FROM integration_slots WHERE project_id=?1",
                    [&project],
                    |r| r.get::<_, String>(0),
                )
                .optional()?
            {
                let occupying = load(db, "tasks", &other)?;
                let mut e =
                    Error::conflict("integration_busy", "Project integration slot is occupied");
                e.details =
                    json!({"task_id":other,"owner_session_id":occupying["lease"]["session_id"]});
                return Err(e);
            }
            db.execute(
                "INSERT INTO integration_slots(project_id,task_id) VALUES(?1,?2)",
                params![project, task],
            )?;
            t["stage"] = json!("integrating");
            new_lease(&mut t, &actor.session_id, "integration", at);
        }
        "complete" => {
            lease(&t, actor, b)?;
            stage(&t, &["integrating"])?;
            no_blocks(&t)?;
            deps_done(db, &t)?;
            let reviewed = oid(b, "reviewed_commit")?;
            exact_review(&t, &reviewed)?;
            let matches: bool = db.query_row(
                "SELECT EXISTS(SELECT 1 FROM integration_slots WHERE project_id=?1 AND task_id=?2)",
                params![project, task],
                |r| r.get(0),
            )?;
            if !matches || t["lease"]["kind"] != "integration" {
                return Err(Error::conflict(
                    "ownership_conflict",
                    "Matching integration slot is required",
                ));
            }
            t["completion"] = json!({"commit":oid(b,"resulting_commit")?,"evidence":strings(b,"evidence",true)?,"completed_by":actor.session_id,"completed_at":stamp(at)});
            t["stage"] = json!("done");
            t["lease"] = Value::Null;
            release(db, &t)?;
        }
        "cancel" => {
            string(b, "reason")?;
            strings(b, "inspection_evidence", true)?;
            t["stage"] = json!("cancelled");
            t["lease"] = Value::Null;
            t["recovery_required"] = json!(false);
            release(db, &t)?;
        }
        "recover" => recover(db, &mut t, b, at)?,
        _ => return Err(Error::not_found()),
    }
    bump(&mut t);
    save(db, "tasks", &t)?;
    actor_event(
        db,
        actor,
        &t,
        &format!(
            "task.{}",
            match action {
                "claim" => "claimed",
                "submit" => "submitted",
                "integrate" => "integrating",
                "complete" => "completed",
                "cancel" => "cancelled",
                _ => action,
            }
            .replace('/', ".")
        ),
        b,
        at,
    )?;
    Ok((200, t))
}
fn recover(db: &Connection, t: &mut Value, b: &Value, at: i64) -> Result<()> {
    string(b, "reason")?;
    strings(b, "inspection_evidence", true)?;
    let action = string(b, "action")?;
    if action != "rework" && t["recovery_required"] != true {
        return Err(Error::conflict(
            "recovery_required",
            "Recovery action requires expired ownership",
        ));
    }
    match action.as_str() {
        "resume" => {
            if b.get("target_session_id").is_some() || b.get("workspace").is_some() {
                return Err(Error::invalid("resume accepts no target or workspace"));
            }
            let holder = t["lease"]["session_id"]
                .as_str()
                .ok_or_else(Error::internal)?
                .to_owned();
            let kind = t["lease"]["kind"]
                .as_str()
                .ok_or_else(Error::internal)?
                .to_owned();
            new_lease(t, &holder, &kind, at);
        }
        "transfer" | "rework" => {
            if action == "transfer" {
                stage(t, &["working", "review"])?;
            } else {
                stage(t, &["review", "ready_to_merge"])?;
            }
            let target = string(b, "target_session_id")?;
            load(db, "sessions", &target)?;
            if action == "transfer" && t["lease"]["session_id"] == target {
                return Err(Error::invalid(
                    "Transfer target must differ from old lease holder",
                ));
            }
            if action == "rework" || t["stage"] == "working" {
                let w = workspace(db, t, b, &target)?;
                t["workspace"] = w;
                t["owner_session_id"] = json!(target);
                t["submission"] = Value::Null;
                t["review"] = Value::Null;
                t["stage"] = json!("working");
                new_lease(t, &target, "implementation", at);
            } else {
                if b.get("workspace").is_some() {
                    return Err(Error::invalid("Review transfer accepts no workspace"));
                }
                if t["owner_session_id"] == target || t["submission"]["submitted_by"] == target {
                    return Err(Error::forbidden());
                }
                new_lease(t, &target, "review", at);
            }
        }
        "abandon" => {
            if b.get("target_session_id").is_some() || b.get("workspace").is_some() {
                return Err(Error::invalid("abandon accepts no target or workspace"));
            }
            t["stage"] = json!("ready");
            for key in [
                "owner_session_id",
                "lease",
                "submission",
                "review",
                "workspace",
            ] {
                t[key] = Value::Null;
            }
            release(db, t)?;
        }
        _ => return Err(Error::invalid("Unknown recovery action")),
    }
    t["recovery_required"] = json!(false);
    Ok(())
}
