mod common;
use axum::{body::Body, http::Request};
use common::*;
use http_body_util::BodyExt;
use serde_json::{Value, json};
use tower::ServiceExt;

async fn raw(f: &Fixture, uri: &str, key: &str, body: &str) -> (u16, Value) {
    let req = Request::builder()
        .method("POST")
        .uri(uri)
        .header("Authorization", format!("Bearer {ALICE}"))
        .header("Idempotency-Key", key)
        .header("Content-Type", "application/json")
        .body(Body::from(body.to_string()))
        .unwrap();
    let response = f.app.clone().oneshot(req).await.unwrap();
    let status = response.status().as_u16();
    let data = response.into_body().collect().await.unwrap().to_bytes();
    (
        status,
        serde_json::from_slice(&data).unwrap_or_else(|_| {
            panic!("non-JSON HTTP {status}: {}", String::from_utf8_lossy(&data))
        }),
    )
}

#[tokio::test]
async fn malformed_json_unknown_fields_and_invalid_keys_use_structured_errors() {
    let f = Fixture::new().await;
    let t = f
        .approved(vec![task("protocol", vec![], vec![])])
        .await
        .remove(0);
    let route = format!("/v1/tasks/{}/claim", id(&t));
    for body in ["{broken", "null", "[]", "{\"expected_revision\":\"two\"}"] {
        error(
            raw(&f, &route, "qa-malformed", body).await,
            400,
            "invalid_request",
        );
    }
    let body = json!({"expected_revision":revision(&t),"workspace":workspace(ALICE,"protocol"),"owner_session_id":BOB});
    error(
        post(&f.app, ALICE, &route, body).await,
        400,
        "invalid_request",
    );
    for key in [String::new(), "x".repeat(129)] {
        error(request(&f.app,Some(ALICE),"POST",&route,Some(json!({"expected_revision":revision(&t),"workspace":workspace(ALICE,"protocol")})),Some(&key)).await,400,"invalid_request");
    }
    assert_eq!(f.task(&t).await, t);
}

#[tokio::test]
async fn idempotency_compares_parsed_json_rather_than_object_key_order() {
    let f = Fixture::new().await;
    let t = f
        .approved(vec![task("canonical-json", vec![], vec![])])
        .await
        .remove(0);
    let route = format!("/v1/tasks/{}/comment", id(&t));
    let first = format!(
        "{{\"expected_revision\":{},\"message\":\"Same request\",\"reply_to_event_id\":null}}",
        revision(&t)
    );
    let reordered = format!(
        "{{\"reply_to_event_id\":null, \"message\":\"Same request\", \"expected_revision\":{}}}",
        revision(&t)
    );
    let original = raw(&f, &route, "qa-json-key-order", &first).await;
    assert_eq!(original.0, 200, "{}", original.1);
    let events = f.events().await;
    assert_eq!(
        raw(&f, &route, "qa-json-key-order", &reordered).await,
        original
    );
    assert_eq!(f.events().await, events);
}

#[tokio::test]
async fn leases_last_thirty_minutes_from_server_transaction_time() {
    let f = Fixture::new().await;
    let t = f
        .approved(vec![task("duration", vec![], vec![])])
        .await
        .remove(0);
    let before = chrono::Utc::now();
    let working = f.claim(ALICE, &t).await;
    let after = chrono::Utc::now();
    let expiry =
        chrono::DateTime::parse_from_rfc3339(working["lease"]["expires_at"].as_str().unwrap())
            .unwrap()
            .with_timezone(&chrono::Utc);
    let transaction_time = expiry - chrono::Duration::seconds(1800);
    // RFC3339 servers may truncate subsecond precision.
    assert!(
        transaction_time >= before - chrono::Duration::seconds(1) && transaction_time <= after,
        "lease expiry {expiry} outside 1800s transaction window {before}..{after}"
    );
}
