use agent_work_server::{Config, Store, router};
use clap::{Parser, Subcommand};
use std::path::PathBuf;
#[derive(Parser)]
#[command(version, about = "Shared agent work ownership board")]
struct Cli {
    #[command(subcommand)]
    command: Command,
}
#[derive(Subcommand)]
enum Command {
    Init {
        #[arg(long)]
        database: PathBuf,
    },
    Migrate {
        #[arg(long)]
        database: PathBuf,
    },
    Check {
        #[arg(long)]
        config: PathBuf,
    },
    Serve {
        #[arg(long)]
        config: PathBuf,
    },
}
#[tokio::main]
async fn main() -> anyhow::Result<()> {
    match Cli::parse().command {
        Command::Init { database } => {
            Store::init(&database)?;
            println!("Store initialized");
        }
        Command::Migrate { database } => {
            if Store::migrate(&database)? {
                println!("Database migrated from schema 2 to schema 3");
            } else {
                println!("Database already at schema 3; no changes needed");
            }
        }
        Command::Check { config } => {
            let c = Config::load(&config)?;
            Store::open(&c.database)?;
            println!("Configuration and database OK");
        }
        Command::Serve { config } => {
            let c = Config::load(&config)?;
            let store = Store::open(&c.database)?;
            let listener = tokio::net::TcpListener::bind(c.listen).await?;
            eprintln!("agent-work-server listening on {}", listener.local_addr()?);
            let mut terminate =
                tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())?;
            axum::serve(listener, router(c, store))
                .with_graceful_shutdown(async move {
                    tokio::select! {_=tokio::signal::ctrl_c()=>(),_=terminate.recv()=>()}
                })
                .await?;
        }
    }
    Ok(())
}
