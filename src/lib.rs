//! Bootstrap types. Backend implementation owns this file after bootstrap.
use serde::Deserialize;
use std::{
    net::SocketAddr,
    path::{Path, PathBuf},
};

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Config {
    pub listen: SocketAddr,
    pub database: PathBuf,
    pub tokens: Vec<Token>,
}

#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Token {
    pub name: String,
    pub sha256: String,
    pub session_id: String,
    pub coordinator: bool,
}

impl Config {
    pub fn load(path: &Path) -> anyhow::Result<Self> {
        Ok(toml::from_str(&std::fs::read_to_string(path)?)?)
    }
}

/// Backend must implement explicit initialization, opening, schema, and transactions.
#[derive(Clone, Debug)]
pub struct Store {
    pub database: PathBuf,
}

impl Store {
    pub fn init(_path: &Path) -> anyhow::Result<()> {
        anyhow::bail!("bootstrap only: database initialization is not implemented")
    }
    pub fn open(_path: &Path) -> anyhow::Result<Self> {
        anyhow::bail!("bootstrap only: database access is not implemented")
    }
}

/// Contract entrypoint; backend replaces the bootstrap router.
pub fn router(_config: Config, _store: Store) -> axum::Router {
    axum::Router::new()
}
