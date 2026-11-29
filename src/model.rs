use crate::{Error, Result};
use chrono::{SecondsFormat, Utc};
use serde_json::{Value, json};
use std::collections::BTreeSet;

pub fn now() -> i64 {
    Utc::now().timestamp()
}
pub fn stamp(seconds: i64) -> String {
    chrono::DateTime::from_timestamp(seconds, 0)
        .unwrap()
        .to_rfc3339_opts(SecondsFormat::Secs, true)
}
pub fn id() -> String {
    uuid::Uuid::new_v4().to_string()
}
pub fn fields(v: &Value, allowed: &[&str]) -> Result<()> {
    let map = v
        .as_object()
        .ok_or_else(|| Error::invalid("JSON body must be an object"))?;
    if map.keys().any(|k| !allowed.contains(&k.as_str())) {
        return Err(Error::invalid("Unknown request field"));
    }
    Ok(())
}
pub fn text(v: &Value, k: &str) -> Result<String> {
    v.get(k)
        .and_then(Value::as_str)
        .filter(|s| !s.contains('\0'))
        .map(str::to_owned)
        .ok_or_else(|| Error::invalid(format!("{k} must be a string without NUL")))
}
pub fn string(v: &Value, k: &str) -> Result<String> {
    let value = text(v, k)?;
    if value.trim().is_empty() {
        return Err(Error::invalid(format!("{k} must not be empty")));
    }
    Ok(value)
}
pub fn optional_text(v: &Value, k: &str, nullable: bool) -> Result<Option<Value>> {
    match v.get(k) {
        None => Ok(None),
        Some(Value::Null) if nullable => Ok(Some(Value::Null)),
        Some(_) => Ok(Some(json!(text(v, k)?))),
    }
}
pub fn absolute(s: &str) -> Result<String> {
    let s = s.replace('\\', "/");
    if !s.starts_with('/') || s.contains('\0') || s.split('/').any(|p| p == "..") {
        return Err(Error::invalid(
            "Expected an absolute path without parent traversal",
        ));
    }
    let parts = s
        .split('/')
        .filter(|p| !p.is_empty() && *p != ".")
        .collect::<Vec<_>>();
    Ok(format!("/{}", parts.join("/")))
}
pub fn paths(v: &Value) -> Result<Value> {
    let Some(input) = v.get("paths") else {
        return Ok(json!([]));
    };
    let input = input
        .as_array()
        .ok_or_else(|| Error::invalid("paths must be an array of relative paths"))?;
    let mut out = BTreeSet::new();
    for p in input {
        let p = p
            .as_str()
            .filter(|s| !s.trim().is_empty() && !s.contains('\0'))
            .ok_or_else(|| Error::invalid("Invalid path"))?
            .replace('\\', "/");
        if p.starts_with('/')
            || p.split('/').any(|c| c == "..")
            || (p.as_bytes().get(1) == Some(&b':') && p.as_bytes()[0].is_ascii_alphabetic())
        {
            return Err(Error::invalid(
                "Paths must be relative without drive or parent traversal",
            ));
        }
        let parts = p
            .split('/')
            .filter(|s| !s.is_empty() && *s != ".")
            .collect::<Vec<_>>();
        if parts.is_empty() {
            if p != "." {
                return Err(Error::invalid("Empty normalized path"));
            }
            out.insert(".".to_owned());
        } else {
            out.insert(parts.join("/"));
        }
    }
    Ok(json!(out))
}
pub fn overlap(a: &str, b: &str) -> bool {
    a == b
        || a == "."
        || b == "."
        || a.strip_prefix(b).is_some_and(|s| s.starts_with('/'))
        || b.strip_prefix(a).is_some_and(|s| s.starts_with('/'))
}
pub fn resources(v: &Value) -> Result<Value> {
    let Some(input) = v.get("resources") else {
        return Ok(json!([]));
    };
    let input = input
        .as_array()
        .ok_or_else(|| Error::invalid("resources must be an array of names"))?;
    let mut out = BTreeSet::new();
    for resource in input {
        let name = resource
            .as_str()
            .filter(|s| !s.is_empty() && s.trim() == *s && !s.chars().any(char::is_control))
            .ok_or_else(|| Error::invalid("Resource names must be nonempty without surrounding whitespace or control characters"))?;
        out.insert(name);
    }
    Ok(json!(out))
}
pub fn stale_after_seconds(v: &Value) -> Result<i64> {
    match v.get("stale_after_seconds") {
        None => Ok(1800),
        Some(value) => value
            .as_i64()
            .filter(|n| *n > 0)
            .ok_or_else(|| Error::invalid("stale_after_seconds must be a positive integer")),
    }
}
pub fn revision(obj: &Value, body: &Value) -> Result<()> {
    let requested = body
        .get("expected_revision")
        .and_then(Value::as_i64)
        .filter(|n| *n > 0)
        .ok_or_else(|| Error::invalid("expected_revision must be a positive integer"))?;
    if obj["revision"].as_i64() != Some(requested) {
        let mut e = Error::conflict(
            "revision_conflict",
            "Revision changed. Inspect the current state before choosing an expected revision for a new action.",
        );
        e.details = json!({"current_revision":obj["revision"]});
        return Err(e);
    }
    Ok(())
}
pub fn bump(obj: &mut Value) {
    obj["revision"] = json!(obj["revision"].as_i64().unwrap() + 1);
}
pub fn prepare_task(task: &mut Value, at: i64) -> Result<()> {
    // Normalize the current task view in memory. Events and cached retries retain
    // their original payloads.
    if task["blocker"]
        .as_str()
        .is_some_and(|s| s.trim().is_empty())
    {
        task["blocker"] = Value::Null;
    }
    if task.get("resources").is_none() {
        task["resources"] = json!([]);
    }
    let window = stale_after_seconds(task)?;
    task["stale_after_seconds"] = json!(window);
    let stale = if task["status"] == "working" {
        let seen = task["owner_last_seen_at"]
            .as_str()
            .ok_or_else(Error::internal)?;
        let seen = chrono::DateTime::parse_from_rfc3339(seen)
            .map_err(|_| Error::internal())?
            .timestamp();
        at.saturating_sub(seen) >= window
    } else {
        false
    };
    task["stale"] = json!(stale);
    Ok(())
}
