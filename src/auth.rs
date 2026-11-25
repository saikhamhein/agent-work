use crate::{Config, Error, Token};
use axum::extract::Request;
use sha2::{Digest, Sha256};
use subtle::ConstantTimeEq;

pub(crate) struct Actor {
    pub machine: String,
    pub session_id: String,
}

pub(crate) fn authenticate(config: &Config, request: &Request) -> crate::Result<Token> {
    let auth = request
        .headers()
        .get("authorization")
        .and_then(|h| h.to_str().ok())
        .and_then(|s| s.strip_prefix("Bearer "))
        .filter(|s| !s.is_empty());
    let secret = auth
        .ok_or_else(|| Error::new(401, "unauthorized", "A valid bearer credential is required"))?;
    let hash = format!("{:x}", Sha256::digest(secret.as_bytes()));
    let mut found = None;
    for token in &config.tokens {
        if bool::from(hash.as_bytes().ct_eq(token.sha256.as_bytes())) {
            found = Some(token.clone());
        }
    }
    found.ok_or_else(|| Error::new(401, "unauthorized", "A valid bearer credential is required"))
}
