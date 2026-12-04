//! Authoritative coordination service. No local queue or Git operations.
mod api;
mod auth;
mod client_release;
mod config;
mod feedback;
mod model;
mod mutations;
mod store;
pub use api::router;
pub use config::{Config, Token};
pub use store::Store;

use serde_json::{Value, json};
#[derive(Debug)]
pub(crate) struct Error {
    pub status: u16,
    pub code: &'static str,
    pub message: String,
    pub details: Value,
}
pub(crate) type Result<T> = std::result::Result<T, Error>;
impl Error {
    pub fn new(status: u16, code: &'static str, message: impl Into<String>) -> Self {
        Self {
            status,
            code,
            message: message.into(),
            details: json!({}),
        }
    }
    pub fn invalid(message: impl Into<String>) -> Self {
        Self::new(400, "invalid_request", message)
    }
    pub fn conflict(code: &'static str, message: impl Into<String>) -> Self {
        Self::new(409, code, message)
    }
    pub fn forbidden() -> Self {
        Self::new(403, "forbidden", "This session cannot perform this action")
    }
    pub fn not_found() -> Self {
        Self::new(404, "not_found", "Object not found")
    }
    pub fn body(&self) -> Value {
        json!({"error":{"code":self.code,"message":self.message,"details":self.details}})
    }
    pub fn internal() -> Self {
        Self::new(500, "internal_error", "Internal storage error")
    }
}
impl From<rusqlite::Error> for Error {
    fn from(_: rusqlite::Error) -> Self {
        Self::internal()
    }
}
impl From<serde_json::Error> for Error {
    fn from(_: serde_json::Error) -> Self {
        Self::internal()
    }
}

#[cfg(test)]
mod tests;
