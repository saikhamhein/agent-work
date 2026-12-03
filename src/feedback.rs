//! Service-wide feedback. All writes run inside Store's immediate transaction,
//! including events and persisted idempotency responses.
use crate::{Error, Result, auth::Actor, model::*, store};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::collections::BTreeSet;

fn bounded_text(body: &Value, key: &str, max: usize) -> Result<String> {
    let value = string(body, key)?;
    if value.chars().count() > max {
        return Err(Error::invalid(format!(
            "{key} must be at most {max} characters"
        )));
    }
    Ok(value)
}
fn nullable_text(body: &Value, key: &str, max: usize) -> Result<Option<Value>> {
    match body.get(key) {
        None => Ok(None),
        Some(Value::Null) => Ok(Some(Value::Null)),
        Some(_) => Ok(Some(json!(bounded_text(body, key, max)?))),
    }
}
fn valid_status(s: &str) -> bool {
    matches!(
        s,
        "open" | "accepted" | "implemented" | "declined" | "duplicate"
    )
}
fn valid_category(s: &str) -> bool {
    matches!(s, "bug" | "improvement" | "docs")
}
fn load(db: &Connection, id: &str) -> Result<Value> {
    let (body, votes, comments): (String, i64, i64) = db
        .query_row(
            "SELECT body,(SELECT COUNT(*) FROM feedback_votes WHERE feedback_id=f.id),
         (SELECT COUNT(*) FROM feedback_comments WHERE feedback_id=f.id)
         FROM feedback f WHERE id=?1",
            [id],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        )
        .optional()?
        .ok_or_else(Error::not_found)?;
    let mut value: Value = serde_json::from_str(&body)?;
    value["support_count"] = json!(votes);
    value["comment_count"] = json!(comments);
    Ok(value)
}
fn save(db: &Connection, value: &Value) -> Result<()> {
    let mut body = value.clone();
    let map = body.as_object_mut().ok_or_else(Error::internal)?;
    map.remove("support_count");
    map.remove("comment_count");
    db.execute(
        "INSERT INTO feedback(id,created_by,source_project_id,duplicate_of,implementation_task_id,body)
         VALUES(?1,?2,?3,?4,?5,?6) ON CONFLICT(id) DO UPDATE SET
         duplicate_of=excluded.duplicate_of,implementation_task_id=excluded.implementation_task_id,body=excluded.body",
        params![value["id"].as_str(),value["created_by"].as_str(),value["source_project_id"].as_str(),
            value["duplicate_of"].as_str(),value["implementation_task_id"].as_str(),serde_json::to_string(&body)?],
    )?;
    Ok(())
}
fn feedback_event(
    db: &Connection,
    actor: &Actor,
    id: &str,
    kind: &str,
    mut data: Value,
    at: i64,
) -> Result<()> {
    data.as_object_mut()
        .ok_or_else(Error::internal)?
        .remove("expected_revision");
    data["feedback_id"] = json!(id);
    store::event(db, None, None, &actor.session_id, kind, &data, at)
}
fn require_canonical(value: &Value) -> Result<()> {
    if value["status"] == "duplicate" {
        let mut error = Error::conflict(
            "invalid_state",
            "This report is a duplicate. Add evidence or support to its canonical report.",
        );
        error.details = json!({"canonical_feedback_id":value["duplicate_of"]});
        return Err(error);
    }
    Ok(())
}

pub(crate) fn mutate(
    db: &Connection,
    actor: &Actor,
    parts: &[&str],
    body: &Value,
    at: i64,
) -> Result<(u16, Value)> {
    match parts {
        ["v1", "feedback"] => {
            fields(
                body,
                &["title", "description", "category", "source_project_id"],
            )?;
            let title = bounded_text(body, "title", 200)?;
            let description = bounded_text(body, "description", 16000)?;
            let category = match body.get("category") {
                None => "improvement".to_owned(),
                Some(_) => string(body, "category")?,
            };
            if !valid_category(&category) {
                return Err(Error::invalid("Invalid feedback category"));
            }
            let source = nullable_text(body, "source_project_id", 256)?.unwrap_or(Value::Null);
            if let Some(project) = source.as_str() {
                store::load(db, "projects", project)?;
            }
            let id = id();
            let value = json!({"id":id,"title":title,"description":description,"category":category,
                "status":"open","created_by":actor.session_id,"source_project_id":source,
                "created_at":stamp(at),"updated_at":stamp(at),"revision":1,"duplicate_of":null,
                "implementation_task_id":null,"implementation_ref":null,"resolution":null,
                "support_count":0,"comment_count":0});
            save(db, &value)?;
            let mut data = body.clone();
            data["category"] = value["category"].clone();
            data["revision"] = json!(1);
            feedback_event(db, actor, &id, "feedback.created", data, at)?;
            Ok((201, value))
        }
        ["v1", "feedback", id, "comments"] => {
            fields(body, &["text"])?;
            let text = bounded_text(body, "text", 16000)?;
            require_canonical(&load(db, id)?)?;
            db.execute("INSERT INTO feedback_comments(feedback_id,author_session_id,text,created_at) VALUES(?1,?2,?3,?4)",
                params![id,actor.session_id,text,stamp(at)])?;
            let comment_id = db.last_insert_rowid();
            let value = json!({"id":comment_id,"feedback_id":id,"author_session_id":actor.session_id,"text":text,"created_at":stamp(at)});
            feedback_event(
                db,
                actor,
                id,
                "feedback.commented",
                json!({"comment_id":comment_id,"text":text}),
                at,
            )?;
            Ok((201, value))
        }
        ["v1", "feedback", id, "vote"] => {
            fields(body, &[])?;
            require_canonical(&load(db, id)?)?;
            let changed = db.execute("INSERT INTO feedback_votes(feedback_id,session_id,created_at) VALUES(?1,?2,?3) ON CONFLICT(feedback_id,session_id) DO NOTHING",
                params![id,actor.session_id,stamp(at)])?;
            let created: String = db.query_row(
                "SELECT created_at FROM feedback_votes WHERE feedback_id=?1 AND session_id=?2",
                params![id, actor.session_id],
                |r| r.get(0),
            )?;
            if changed == 1 {
                feedback_event(
                    db,
                    actor,
                    id,
                    "feedback.voted",
                    json!({"session_id":actor.session_id}),
                    at,
                )?;
            }
            Ok((
                200,
                json!({"feedback_id":id,"session_id":actor.session_id,"created_at":created}),
            ))
        }
        ["v1", "feedback", id, "update"] => update(db, actor, id, body, at),
        _ => Err(Error::not_found()),
    }
}
fn update(db: &Connection, actor: &Actor, id: &str, body: &Value, at: i64) -> Result<(u16, Value)> {
    fields(
        body,
        &[
            "expected_revision",
            "reason",
            "status",
            "duplicate_of",
            "implementation_task_id",
            "implementation_ref",
        ],
    )?;
    let reason = bounded_text(body, "reason", 16000)?;
    let status = body
        .get("status")
        .map(|_| string(body, "status"))
        .transpose()?;
    if status.as_deref().is_some_and(|s| !valid_status(s)) {
        return Err(Error::invalid("Invalid feedback status"));
    }
    let duplicate = nullable_text(body, "duplicate_of", 256)?;
    let task = nullable_text(body, "implementation_task_id", 256)?;
    let reference = nullable_text(body, "implementation_ref", 2000)?;
    let mut value = load(db, id)?;
    revision(&value, body)?;
    if let Some(status) = status {
        value["status"] = json!(status);
    }
    if let Some(duplicate) = duplicate {
        value["duplicate_of"] = duplicate;
    }
    if let Some(task) = task {
        if let Some(task_id) = task.as_str() {
            store::load(db, "tasks", task_id)?;
        }
        value["implementation_task_id"] = task;
    }
    if let Some(reference) = reference {
        value["implementation_ref"] = reference;
    }
    if value["status"] == "duplicate" {
        let target = value["duplicate_of"]
            .as_str()
            .ok_or_else(|| Error::invalid("duplicate status requires duplicate_of"))?;
        if target == id {
            return Err(Error::conflict(
                "invalid_state",
                "A report cannot duplicate itself",
            ));
        }
        require_canonical(&load(db, target)?)?;
        let incoming: bool = db.query_row(
            "SELECT EXISTS(SELECT 1 FROM feedback WHERE duplicate_of=?1)",
            [id],
            |r| r.get(0),
        )?;
        if incoming {
            return Err(Error::conflict(
                "invalid_state",
                "Other reports point to this canonical report; duplicate chains are not allowed",
            ));
        }
    } else {
        value["duplicate_of"] = Value::Null;
    }
    if value["status"] == "implemented"
        && value["implementation_ref"]
            .as_str()
            .is_none_or(|s| s.trim().is_empty())
    {
        return Err(Error::invalid(
            "implemented requires a nonblank implementation_ref and a reason describing validation",
        ));
    }
    value["resolution"] = json!(reason);
    value["updated_at"] = json!(stamp(at));
    bump(&mut value);
    save(db, &value)?;
    let mut data = body.clone();
    for field in [
        "status",
        "duplicate_of",
        "implementation_task_id",
        "implementation_ref",
        "revision",
    ] {
        data[field] = value[field].clone();
    }
    feedback_event(db, actor, id, "feedback.updated", data, at)?;
    Ok((200, value))
}

struct Query<'a> {
    values: &'a [(String, String)],
    after: i64,
    limit: i64,
}
impl<'a> Query<'a> {
    fn new(values: &'a [(String, String)], allowed: &[&str], max_limit: i64) -> Result<Self> {
        let mut seen = BTreeSet::new();
        for (key, value) in values {
            if !allowed.contains(&key.as_str()) || !seen.insert(key) {
                return Err(Error::invalid("Unknown or repeated query parameter"));
            }
            if value.contains('\0') || value.chars().count() > 16000 {
                return Err(Error::invalid("Invalid or overlong query parameter"));
            }
        }
        let get = |key: &str| {
            values
                .iter()
                .find(|(k, _)| k == key)
                .map(|(_, v)| v.as_str())
        };
        let after = get("after")
            .unwrap_or("0")
            .parse::<i64>()
            .ok()
            .filter(|n| *n >= 0)
            .ok_or_else(|| Error::invalid("Invalid after cursor"))?;
        let limit = get("limit")
            .unwrap_or("50")
            .parse::<i64>()
            .ok()
            .filter(|n| *n > 0 && *n <= max_limit)
            .ok_or_else(|| Error::invalid(format!("Feedback page limit must be 1..{max_limit}")))?;
        Ok(Self {
            values,
            after,
            limit,
        })
    }
    fn get(&self, key: &str) -> Option<&str> {
        self.values
            .iter()
            .find(|(k, _)| k == key)
            .map(|(_, v)| v.as_str())
    }
}
pub(crate) fn read(db: &Connection, parts: &[&str], query: &[(String, String)]) -> Result<Value> {
    match parts {
        ["v1", "feedback"] => {
            let q = Query::new(query, &["q", "status", "category", "after", "limit"], 100)?;
            let status = q.get("status");
            let category = q.get("category");
            if status.is_some_and(|s| !valid_status(s))
                || category.is_some_and(|s| !valid_category(s))
            {
                return Err(Error::invalid("Invalid feedback status or category filter"));
            }
            // instr treats %, _ and backslashes literally; SQLite lower folds ASCII.
            let mut statement = db.prepare("SELECT seq,id FROM feedback f WHERE seq>?1
                AND (?2 IS NULL OR json_extract(body,'$.status')=?2)
                AND (?3 IS NULL OR json_extract(body,'$.category')=?3)
                AND (?4='' OR instr(lower(json_extract(body,'$.title')),lower(?4))>0
                    OR instr(lower(json_extract(body,'$.description')),lower(?4))>0
                    OR EXISTS(SELECT 1 FROM feedback_comments c WHERE c.feedback_id=f.id AND instr(lower(c.text),lower(?4))>0))
                ORDER BY seq LIMIT ?5")?;
            let rows = statement
                .query_map(
                    params![q.after, status, category, q.get("q").unwrap_or(""), q.limit],
                    |r| Ok((r.get::<_, i64>(0)?, r.get::<_, String>(1)?)),
                )?
                .collect::<rusqlite::Result<Vec<_>>>()?;
            let next = rows.last().map(|(seq, _)| *seq).unwrap_or(q.after);
            let items = rows
                .into_iter()
                .map(|(_, id)| load(db, &id))
                .collect::<Result<Vec<_>>>()?;
            Ok(json!({"items":items,"next_after":next}))
        }
        ["v1", "feedback", id] => {
            Query::new(query, &[], 100)?;
            load(db, id)
        }
        ["v1", "feedback", id, "comments"] => {
            let q = Query::new(query, &["after", "limit"], 100)?;
            load(db, id)?;
            let items = db.prepare("SELECT id,author_session_id,text,created_at FROM feedback_comments WHERE feedback_id=?1 AND id>?2 ORDER BY id LIMIT ?3")?
                .query_map(params![id,q.after,q.limit], |r| Ok(json!({"id":r.get::<_,i64>(0)?,"feedback_id":id,
                    "author_session_id":r.get::<_,String>(1)?,"text":r.get::<_,String>(2)?,"created_at":r.get::<_,String>(3)?})))?
                .collect::<rusqlite::Result<Vec<_>>>()?;
            Ok(
                json!({"next_after":items.last().map(|v| v["id"].clone()).unwrap_or(json!(q.after)),"items":items}),
            )
        }
        ["v1", "feedback", id, "events"] => {
            let q = Query::new(query, &["after", "limit"], 500)?;
            load(db, id)?;
            let rows = db.prepare("SELECT id,actor_session_id,kind,data,created_at FROM events WHERE json_extract(data,'$.feedback_id')=?1 AND id>?2 ORDER BY id LIMIT ?3")?
                .query_map(params![id,q.after,q.limit], |r| Ok((r.get::<_,i64>(0)?,r.get::<_,String>(1)?,r.get::<_,String>(2)?,r.get::<_,String>(3)?,r.get::<_,String>(4)?)))?
                .collect::<rusqlite::Result<Vec<_>>>()?;
            let items = rows.into_iter().map(|(id,actor,kind,data,created)| Ok(json!({"id":id,"project_id":null,"task_id":null,
                "actor_session_id":actor,"kind":kind,"data":serde_json::from_str::<Value>(&data)?,"created_at":created}))).collect::<Result<Vec<_>>>()?;
            Ok(
                json!({"next_after":items.last().map(|v| v["id"].clone()).unwrap_or(json!(q.after)),"items":items}),
            )
        }
        _ => Err(Error::not_found()),
    }
}
