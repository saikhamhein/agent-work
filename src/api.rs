use crate::{Config, Error, Store};
use axum::{
    Json, Router,
    body::to_bytes,
    extract::{Request, State},
    http::StatusCode,
    response::{IntoResponse, Response},
};
use serde_json::{Value, json};
use std::sync::Arc;
use tokio::sync::Semaphore;
#[derive(Clone)]
struct App {
    config: Arc<Config>,
    store: Store,
    permits: Arc<Semaphore>,
    valid: bool,
}
pub fn router(config: Config, store: Store) -> Router {
    let valid = config.validate().is_ok();
    Router::new().fallback(handle).with_state(App {
        config: Arc::new(config),
        store,
        permits: Arc::new(Semaphore::new(64)),
        valid,
    })
}
impl IntoResponse for Error {
    fn into_response(self) -> Response {
        (
            StatusCode::from_u16(self.status).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR),
            Json(self.body()),
        )
            .into_response()
    }
}
fn decode(s: &str) -> crate::Result<String> {
    let mut out = Vec::new();
    let bytes = s.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        match bytes[i] {
            b'%' => {
                if i + 2 >= bytes.len() {
                    return Err(Error::invalid("Invalid URL encoding"));
                }
                let h = std::str::from_utf8(&bytes[i + 1..i + 3])
                    .map_err(|_| Error::invalid("Invalid URL encoding"))?;
                out.push(
                    u8::from_str_radix(h, 16)
                        .map_err(|_| Error::invalid("Invalid URL encoding"))?,
                );
                i += 3;
            }
            b'+' => {
                out.push(b' ');
                i += 1;
            }
            b => {
                out.push(b);
                i += 1;
            }
        }
    }
    String::from_utf8(out).map_err(|_| Error::invalid("Invalid URL encoding"))
}
fn supported(method: &str, path: &str) -> bool {
    let parts = path.trim_start_matches('/').split('/').collect::<Vec<_>>();
    matches!(
        (method, parts.as_slice()),
        (
            "GET",
            ["v1", "health"]
                | ["v1", "client-release"]
                | ["v1", "client-release", "offer"]
                | ["v1", "summary"]
                | ["v1", "feedback"]
                | ["v1", "feedback", _]
                | ["v1", "feedback", _, "comments" | "events"]
                | ["v1", "sessions", "me"]
                | ["v1", "projects"]
                | ["v1", "projects", _]
                | ["v1", "tasks", _]
                | [
                    "v1",
                    "projects",
                    _,
                    "mappings" | "tasks" | "context" | "status" | "events"
                ]
        ) | (
            "POST",
            ["v1", "sessions"]
                | ["v1", "projects"]
                | ["v1", "projects", _, "mappings" | "tasks"]
                | ["v1", "feedback"]
                | ["v1", "feedback", _, "comments" | "vote" | "update"]
                | [
                    "v1",
                    "tasks",
                    _,
                    "claim" | "checkpoint" | "release" | "complete" | "takeover" | "cancel"
                ]
        )
    )
}
async fn handle(State(app): State<App>, request: Request) -> Response {
    match run(app, request).await {
        Ok((status, body)) => (
            StatusCode::from_u16(status).unwrap_or(StatusCode::OK),
            Json(body),
        )
            .into_response(),
        Err(e) => e.into_response(),
    }
}
async fn run(app: App, request: Request) -> crate::Result<(u16, Value)> {
    if !app.valid {
        return Err(Error::internal());
    }
    let machine = crate::auth::authenticate(&app.config, &request)?.machine;
    let method = request.method().as_str().to_owned();
    let path = request.uri().path().to_owned();
    if !supported(&method, &path) {
        return Err(Error::not_found());
    }
    let release_read = method == "GET"
        && matches!(
            path.as_str(),
            "/v1/client-release" | "/v1/client-release/offer"
        );
    let notice_read = method == "GET"
        && (matches!(path.as_str(), "/v1/health" | "/v1/summary")
            || matches!(
                path.trim_start_matches('/')
                    .split('/')
                    .collect::<Vec<_>>()
                    .as_slice(),
                ["v1", "projects", _, "context" | "status"]
            ));
    let headers = (release_read || notice_read).then(|| request.headers().clone());
    let session_id = if method == "GET" && (path == "/v1/health" || release_read) {
        String::new()
    } else {
        let values = request.headers().get_all("x-agent-session");
        if values.iter().count() != 1 {
            return Err(Error::invalid(
                "One X-Agent-Session ownership ID is required",
            ));
        }
        values
            .iter()
            .next()
            .and_then(|v| v.to_str().ok())
            .filter(|v| !v.trim().is_empty() && v.len() <= 256)
            .ok_or_else(|| Error::invalid("Invalid X-Agent-Session ownership ID"))?
            .to_owned()
    };
    let actor = crate::auth::Actor {
        machine,
        session_id,
    };
    let mut query = Vec::new();
    for pair in request
        .uri()
        .query()
        .unwrap_or("")
        .split('&')
        .filter(|s| !s.is_empty())
    {
        let (key, value) = pair.split_once('=').unwrap_or((pair, ""));
        query.push((decode(key)?, decode(value)?));
    }
    if method == "POST" && !query.is_empty() {
        return Err(Error::invalid(
            "Mutation URLs do not accept query parameters",
        ));
    }
    let key = request
        .headers()
        .get("idempotency-key")
        .and_then(|v| v.to_str().ok())
        .map(str::to_owned);
    let bytes = to_bytes(request.into_body(), 1024 * 1024)
        .await
        .map_err(|_| Error::invalid("Request body is too large or unreadable"))?;
    if release_read {
        if !query.is_empty() || !bytes.is_empty() {
            return Err(Error::invalid(
                "Client release reads do not accept query parameters or a body",
            ));
        }
        return Ok((
            200,
            if path == "/v1/client-release" {
                crate::client_release::bundle()?.clone()
            } else {
                crate::client_release::offer(
                    headers.as_ref().unwrap(),
                    chrono::Utc::now().timestamp(),
                )?
            },
        ));
    }
    let body = if method == "POST" {
        serde_json::from_slice(&bytes).map_err(|_| Error::invalid("Malformed JSON body"))?
    } else {
        json!({})
    };
    let permit = app
        .permits
        .try_acquire_owned()
        .map_err(|_| Error::new(500, "internal_error", "Service busy; retry later"))?;
    let (status, mut response) = tokio::task::spawn_blocking(move || {
        let _permit = permit;
        app.store.request(actor, method, path, query, body, key)
    })
    .await
    .map_err(|_| Error::internal())??;
    if notice_read {
        response["client_update"] = crate::client_release::offer(
            headers.as_ref().unwrap(),
            chrono::Utc::now().timestamp(),
        )?;
    }
    Ok((status, response))
}
