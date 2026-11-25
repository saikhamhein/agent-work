mod common;
use common::*;
use serde_json::json;

#[tokio::test]
async fn one_machine_credential_registers_multiple_ownership_sessions_without_config_changes() {
    let mut f = Fixture::new().await;
    let second = "second-chat-on-a";
    let session_body =
        json!({"provider":"claude","machine":A,"native_chat_id":"actual-second-chat"}).to_string();
    let registered = ok(
        raw_as(
            &f.app,
            Some(A),
            Some(second),
            "POST",
            "/v1/sessions",
            &session_body,
            Some("register-second"),
        )
        .await,
        201,
    );
    assert_eq!(registered["id"], second);
    assert_eq!(registered["machine"], A);
    assert_eq!(f.config.tokens.len(), 3);
    assert_eq!(
        ok(
            raw_as(
                &f.app,
                Some(A),
                Some(second),
                "POST",
                "/v1/sessions",
                &session_body,
                Some("register-second")
            )
            .await,
            201
        ),
        registered
    );
    let task = f.create("Owned by first chat", vec!["src"]).await;
    let held = f.claim(A, &task).await;
    let checkpoint = json!({"expected_revision":rev(&held),"summary":"Another chat cannot write the owner ticket"}).to_string();
    error(
        raw_as(
            &f.app,
            Some(A),
            Some(second),
            "POST",
            &format!("/v1/tasks/{}/checkpoint", id(&held)),
            &checkpoint,
            Some("wrong-owner"),
        )
        .await,
        403,
        "forbidden",
    );
    let context = ok(
        raw_as(
            &f.app,
            Some(A),
            Some(second),
            "GET",
            &format!("/v1/projects/{}/context", f.pid()),
            "",
            None,
        )
        .await,
        200,
    );
    assert_eq!(context["session"]["id"], second);
    assert!(
        context["tasks"]
            .as_array()
            .unwrap()
            .iter()
            .any(|t| t["owner_session_id"] == A)
    );
    f.restart();
    assert_eq!(
        ok(
            raw_as(
                &f.app,
                Some(A),
                Some(second),
                "GET",
                "/v1/sessions/me",
                "",
                None
            )
            .await,
            200
        ),
        registered
    );
    assert_eq!(f.current(&held).await, held);
}

#[tokio::test]
async fn machine_auth_prevents_foreign_session_selection_and_cached_replay() {
    let f = Fixture::new().await;
    let body = json!({"name":"Replay boundary"}).to_string();
    ok(
        raw_as(
            &f.app,
            Some(A),
            Some(A),
            "POST",
            "/v1/projects",
            &body,
            Some("same-key"),
        )
        .await,
        201,
    );
    error(
        raw_as(
            &f.app,
            Some(B),
            Some(A),
            "POST",
            "/v1/projects",
            &body,
            Some("same-key"),
        )
        .await,
        403,
        "forbidden",
    );
    error(
        raw_as(&f.app, Some(B), Some(A), "GET", "/v1/sessions/me", "", None).await,
        403,
        "forbidden",
    );
    let registration = json!({"provider":"codex","machine":A,"native_chat_id":"spoof"}).to_string();
    error(
        raw_as(
            &f.app,
            Some(B),
            Some("foreign-registration"),
            "POST",
            "/v1/sessions",
            &registration,
            Some("register-foreign"),
        )
        .await,
        403,
        "forbidden",
    );
    error(
        raw_as(
            &f.app,
            Some(B),
            Some(A),
            "POST",
            "/v1/sessions",
            &registration,
            Some("register-collision"),
        )
        .await,
        403,
        "forbidden",
    );
    error(
        raw_as(&f.app, Some(A), None, "GET", "/v1/projects", "", None).await,
        400,
        "invalid_request",
    );
    ok(
        raw_as(&f.app, Some(A), None, "GET", "/v1/health", "", None).await,
        200,
    );
    error(
        raw_as(&f.app, None, Some(A), "GET", "/v1/health", "", None).await,
        401,
        "unauthorized",
    );
}

#[tokio::test]
async fn idempotency_is_per_chat_even_when_machine_credential_is_shared() {
    let f = Fixture::new().await;
    let second = "another-a";
    let registration = json!({"provider":"deepseek","machine":A}).to_string();
    ok(
        raw_as(
            &f.app,
            Some(A),
            Some(second),
            "POST",
            "/v1/sessions",
            &registration,
            Some("register"),
        )
        .await,
        201,
    );
    let body = json!({"name":"Same text, different actor"}).to_string();
    let one = ok(
        raw_as(
            &f.app,
            Some(A),
            Some(A),
            "POST",
            "/v1/projects",
            &body,
            Some("shared-key"),
        )
        .await,
        201,
    );
    let two = ok(
        raw_as(
            &f.app,
            Some(A),
            Some(second),
            "POST",
            "/v1/projects",
            &body,
            Some("shared-key"),
        )
        .await,
        201,
    );
    assert_ne!(one["id"], two["id"]);
}

#[test]
fn config_rejects_session_credentials_and_duplicate_machines() {
    use agent_work_server::{Config, Token};
    let old = format!(
        "name='old'\nsha256='{}'\nsession_id='old-session'",
        "a".repeat(64)
    );
    assert!(toml::from_str::<Token>(&old).is_err());
    let config = Config {
        listen: "127.0.0.1:8790".parse().unwrap(),
        database: "/tmp/board.sqlite".into(),
        tokens: vec![
            Token {
                name: "one".into(),
                sha256: "a".repeat(64),
                machine: "same-host".into(),
            },
            Token {
                name: "two".into(),
                sha256: "b".repeat(64),
                machine: "same-host".into(),
            },
        ],
    };
    assert!(config.validate().is_err());
}
