use serde::Deserialize;
use std::{
    collections::HashSet,
    net::SocketAddr,
    path::{Path, PathBuf},
};

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Config {
    pub listen: SocketAddr,
    pub database: PathBuf,
    pub tokens: Vec<Token>,
}
#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Token {
    pub name: String,
    pub sha256: String,
    pub session_id: String,
}
impl Config {
    pub fn load(path: &Path) -> anyhow::Result<Self> {
        let value: Self = toml::from_str(&std::fs::read_to_string(path)?)
            .map_err(|_| anyhow::anyhow!("Invalid server configuration"))?;
        value.validate()?;
        Ok(value)
    }
    pub fn validate(&self) -> anyhow::Result<()> {
        anyhow::ensure!(self.listen.ip().is_loopback(), "listen must be loopback");
        anyhow::ensure!(self.database.is_absolute(), "database must be absolute");
        anyhow::ensure!(!self.tokens.is_empty(), "at least one token is required");
        let (mut names, mut hashes, mut sessions) =
            (HashSet::new(), HashSet::new(), HashSet::new());
        for t in &self.tokens {
            anyhow::ensure!(
                !t.name.trim().is_empty() && !t.name.contains('\0') && names.insert(&t.name),
                "token names must be nonempty and unique"
            );
            anyhow::ensure!(
                !t.session_id.trim().is_empty()
                    && !t.session_id.contains('\0')
                    && sessions.insert(&t.session_id),
                "session IDs must be nonempty and unique"
            );
            anyhow::ensure!(
                t.sha256.len() == 64
                    && t.sha256
                        .bytes()
                        .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)),
                "invalid token hash"
            );
            anyhow::ensure!(hashes.insert(&t.sha256), "duplicate token hash");
        }
        Ok(())
    }
}
