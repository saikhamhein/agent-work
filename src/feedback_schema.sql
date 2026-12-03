CREATE TABLE feedback (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    created_by TEXT NOT NULL REFERENCES sessions(id),
    source_project_id TEXT REFERENCES projects(id),
    duplicate_of TEXT REFERENCES feedback(id),
    implementation_task_id TEXT REFERENCES tasks(id),
    body TEXT NOT NULL
);
CREATE INDEX feedback_status_category ON feedback(json_extract(body,'$.status'),json_extract(body,'$.category'),seq);
CREATE INDEX feedback_duplicates ON feedback(duplicate_of);
CREATE TABLE feedback_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    feedback_id TEXT NOT NULL REFERENCES feedback(id),
    author_session_id TEXT NOT NULL REFERENCES sessions(id),
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX feedback_comments_parent ON feedback_comments(feedback_id,id);
CREATE TRIGGER feedback_comments_no_update BEFORE UPDATE ON feedback_comments BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TRIGGER feedback_comments_no_delete BEFORE DELETE ON feedback_comments BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TABLE feedback_votes (
    feedback_id TEXT NOT NULL REFERENCES feedback(id),
    session_id TEXT NOT NULL REFERENCES sessions(id),
    created_at TEXT NOT NULL,
    PRIMARY KEY(feedback_id,session_id)
);
CREATE TRIGGER feedback_votes_no_update BEFORE UPDATE ON feedback_votes BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE TRIGGER feedback_votes_no_delete BEFORE DELETE ON feedback_votes BEGIN SELECT RAISE(ABORT,'append only'); END;
CREATE INDEX events_feedback ON events(json_extract(data,'$.feedback_id'),id);
PRAGMA user_version=3;
