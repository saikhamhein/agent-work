//! A complete client package fixed by the server build, separate from board data.
use crate::{Error, Result};
use axum::http::HeaderMap;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, sync::OnceLock};

pub const MAX_BYTES: usize = 2 * 1024 * 1024;
const FILES: &[(&str, &str)] = &[
    ("agent_work.py", include_str!("../client/agent_work.py")),
    (
        "client-update.py",
        include_str!("../deploy/client-update.py"),
    ),
    ("SKILL.md", include_str!("../skill/agent-work/SKILL.md")),
];

fn hash(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

fn build(files: &[(&str, &str)]) -> std::result::Result<Value, &'static str> {
    let mut entries = BTreeMap::new();
    for (path, content) in files {
        if entries
            .insert(
                *path,
                json!({"sha256": hash(content.as_bytes()), "content": content}),
            )
            .is_some()
        {
            return Err("Duplicate embedded release path");
        }
    }
    // Canonical identity: sorted UTF-8 path, NUL, lowercase SHA-256, newline.
    let canonical: String = entries
        .iter()
        .map(|(path, entry)| format!("{path}\0{}\n", entry["sha256"].as_str().unwrap()))
        .collect();
    let bundle = json!({"protocol": 2, "release": hash(canonical.as_bytes()), "files": entries});
    if serde_json::to_vec(&bundle)
        .map_err(|_| "Invalid embedded release")?
        .len()
        > MAX_BYTES
    {
        return Err("Embedded client release exceeds 2 MiB");
    }
    Ok(bundle)
}

/// Only compile-time bytes are served; requests cannot select local files or URLs.
pub fn bundle() -> Result<&'static Value> {
    static RELEASE: OnceLock<std::result::Result<Value, &'static str>> = OnceLock::new();
    RELEASE
        .get_or_init(|| build(FILES))
        .as_ref()
        .map_err(|_| Error::internal())
}

fn single_header<'a>(headers: &'a HeaderMap, name: &str) -> Option<&'a str> {
    let mut values = headers.get_all(name).iter();
    let value = values.next()?;
    if values.next().is_some() {
        return None;
    }
    value.to_str().ok()
}

/// Headers affect only this caller's reminder. They never grant installation authority
/// or establish evidence that the agent prompted a user or adopted a release.
pub fn offer(headers: &HeaderMap, now: i64) -> Result<Value> {
    let release = bundle()?["release"].as_str().ok_or_else(Error::internal)?;
    let available = single_header(headers, "x-agent-work-client-release") != Some(release);
    let deferred = available
        && single_header(headers, "x-agent-work-deferred-release") == Some(release)
        && single_header(headers, "x-agent-work-defer-until")
            .and_then(|value| value.parse::<i64>().ok())
            .is_some_and(|until| until > now && until <= now.saturating_add(12 * 60 * 60));
    Ok(json!({
        "protocol": 2,
        "release": release,
        "approval_required": true,
        "available": available,
        "deferred": deferred,
        "components": ["client", "updater", "skill"]
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::http::HeaderValue;

    #[test]
    fn identity_binds_sorted_paths_and_every_byte() {
        let base = build(&[("b", "two"), ("a", "one")]).unwrap();
        assert_eq!(base, build(&[("a", "one"), ("b", "two")]).unwrap());
        assert_ne!(
            base["release"],
            build(&[("a", "one"), ("b", "changed")]).unwrap()["release"]
        );
        assert_ne!(
            base["release"],
            build(&[("a", "one"), ("c", "two")]).unwrap()["release"]
        );
        assert!(build(&[("a", "one"), ("a", "two")]).is_err());
        let canonical = format!("a\0{}\nb\0{}\n", hash(b"one"), hash(b"two"));
        assert_eq!(base["release"], hash(canonical.as_bytes()));
    }

    #[test]
    fn embedded_release_is_complete_and_bounded() {
        let bundle = bundle().unwrap();
        assert_eq!(bundle["protocol"], 2);
        assert_eq!(bundle["files"].as_object().unwrap().len(), 3);
        for (name, content) in FILES {
            assert_eq!(bundle["files"][name]["content"], *content);
            assert_eq!(bundle["files"][name]["sha256"], hash(content.as_bytes()));
        }
        assert!(serde_json::to_vec(bundle).unwrap().len() <= MAX_BYTES);
        assert!(build(&[("large", &"x".repeat(MAX_BYTES))]).is_err());
    }

    #[test]
    fn reminders_are_exact_release_bound_and_expire_without_authority() {
        let mut headers = HeaderMap::new();
        let release = bundle().unwrap()["release"].as_str().unwrap();
        let absent = offer(&headers, 100).unwrap();
        assert_eq!(absent["available"], true);
        assert_eq!(absent["deferred"], false);
        assert!(absent.get("files").is_none());
        headers.insert(
            "x-agent-work-client-release",
            HeaderValue::from_str(release).unwrap(),
        );
        assert_eq!(offer(&headers, 100).unwrap()["available"], false);
        headers.remove("x-agent-work-client-release");
        headers.insert(
            "x-agent-work-deferred-release",
            HeaderValue::from_str(release).unwrap(),
        );
        for (until, deferred) in [
            ("101", true),
            ("43300", true),
            ("43301", false),
            ("100", false),
            ("-1", false),
            ("bad", false),
        ] {
            headers.insert("x-agent-work-defer-until", HeaderValue::from_static(until));
            let offer = offer(&headers, 100).unwrap();
            assert_eq!(offer["deferred"], deferred);
            assert_eq!(offer["approval_required"], true);
        }
        headers.insert("x-agent-work-defer-until", HeaderValue::from_static("101"));
        headers.insert(
            "x-agent-work-deferred-release",
            HeaderValue::from_static("old"),
        );
        assert_eq!(offer(&headers, 100).unwrap()["deferred"], false);
        headers.insert(
            "x-agent-work-deferred-release",
            HeaderValue::from_str(release).unwrap(),
        );
        headers.append("x-agent-work-defer-until", HeaderValue::from_static("102"));
        assert_eq!(offer(&headers, 100).unwrap()["deferred"], false);
    }
}
