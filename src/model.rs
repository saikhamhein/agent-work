use crate::{Error, Result};
use chrono::{SecondsFormat, Utc};
use serde_json::{Value, json};
use uuid::Uuid;
pub fn now() -> i64 {
    Utc::now().timestamp()
}
pub fn stamp(seconds: i64) -> String {
    chrono::DateTime::from_timestamp(seconds, 0)
        .unwrap()
        .to_rfc3339_opts(SecondsFormat::Secs, true)
}
pub fn id() -> String {
    Uuid::new_v4().to_string()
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
pub fn string(v: &Value, k: &str) -> Result<String> {
    v.get(k)
        .and_then(Value::as_str)
        .filter(|s| !s.trim().is_empty() && !s.contains('\0'))
        .map(str::to_owned)
        .ok_or_else(|| Error::invalid(format!("{k} must be a nonempty string")))
}
pub fn strings(v: &Value, k: &str, required: bool) -> Result<Value> {
    let empty = vec![];
    let a = match v.get(k) {
        None if !required => &empty,
        Some(Value::Array(a)) => a,
        _ => return Err(Error::invalid(format!("{k} must be an array"))),
    };
    if required && a.is_empty() {
        return Err(Error::invalid(format!("{k} must not be empty")));
    }
    if a.iter().any(|x| {
        x.as_str()
            .is_none_or(|s| s.trim().is_empty() || s.contains('\0'))
    }) {
        return Err(Error::invalid(format!(
            "{k} entries must be nonempty strings"
        )));
    }
    Ok(json!(a))
}
pub fn oid(v: &Value, k: &str) -> Result<String> {
    let s = string(v, k)?;
    if ![40, 64].contains(&s.len()) || !s.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err(Error::invalid(format!("{k} must be a full Git object ID")));
    }
    Ok(s.to_ascii_lowercase())
}
pub fn absolute(s: &str) -> Result<String> {
    if !s.starts_with('/') || s.contains('\0') || s.contains('\\') {
        return Err(Error::invalid("Expected absolute POSIX path"));
    }
    let mut parts = vec![];
    for p in s.split('/') {
        match p {
            "" | "." => {}
            ".." => {
                parts.pop();
            }
            _ => parts.push(p),
        }
    }
    Ok(format!("/{}", parts.join("/")))
}
pub fn resources(v: &Value) -> Result<Value> {
    let empty = vec![];
    let a = match v.get("resources") {
        None => &empty,
        Some(Value::Array(a)) => a,
        _ => return Err(Error::invalid("resources must be an array")),
    };
    let mut out = vec![];
    for r in a {
        fields(r, &["kind", "value", "mode"])?;
        let kind = string(r, "kind")?;
        let mut value = string(r, "value")?;
        let resource = match kind.as_str() {
            "named" => {
                if r.get("mode").is_some() {
                    return Err(Error::invalid("Named resources have no mode"));
                }
                value = value.trim().to_owned();
                json!({"kind":kind,"value":value})
            }
            "path" => {
                let mode = string(r, "mode")?;
                if mode != "file" && mode != "directory" {
                    return Err(Error::invalid("Invalid path mode"));
                }
                value = value.replace('\\', "/");
                if value.starts_with('/')
                    || value.contains(':')
                    || value.split('/').any(|p| p == "..")
                {
                    return Err(Error::invalid("Resource path must be repository relative"));
                }
                let normalized = value
                    .split('/')
                    .filter(|p| !p.is_empty() && *p != ".")
                    .collect::<Vec<_>>()
                    .join("/");
                value = if normalized.is_empty() && value == "." && mode == "directory" {
                    ".".into()
                } else if normalized.is_empty() {
                    return Err(Error::invalid("Empty resource path"));
                } else {
                    normalized
                };
                json!({"kind":kind,"value":value,"mode":mode})
            }
            _ => return Err(Error::invalid("Unknown resource kind")),
        };
        if out.iter().any(|other| resource_conflicts(&resource, other)) {
            return Err(Error::invalid("Overlapping resource declarations"));
        }
        out.push(resource);
    }
    Ok(json!(out))
}
/// Ancestor conflicts include inconsistent file-as-directory declarations.
pub fn overlap(a: &Value, b: &Value) -> bool {
    if a["kind"] != b["kind"] {
        return false;
    }
    let (a, b) = (
        a["value"].as_str().unwrap_or(""),
        b["value"].as_str().unwrap_or(""),
    );
    if a == b {
        return true;
    }
    a == "."
        || b == "."
        || a.strip_prefix(b).is_some_and(|s| s.starts_with('/'))
        || b.strip_prefix(a).is_some_and(|s| s.starts_with('/'))
}
pub fn resource_conflicts(a: &Value, b: &Value) -> bool {
    if a["kind"] == "named" || b["kind"] == "named" {
        a["kind"] == b["kind"] && a["value"] == b["value"]
    } else {
        overlap(a, b)
    }
}
pub fn revision(obj: &Value, body: &Value) -> Result<()> {
    let requested = body
        .get("expected_revision")
        .and_then(Value::as_i64)
        .filter(|n| *n > 0)
        .ok_or_else(|| Error::invalid("expected_revision is required"))?;
    if obj["revision"].as_i64() != Some(requested) {
        let mut e = Error::conflict("revision_conflict", "Object revision changed");
        e.details = json!({"current_revision":obj["revision"]});
        return Err(e);
    }
    Ok(())
}
pub fn bump(obj: &mut Value) {
    obj["revision"] = json!(obj["revision"].as_i64().unwrap() + 1);
}
pub fn terminal(t: &Value) -> bool {
    matches!(t["stage"].as_str(), Some("done" | "cancelled"))
}
