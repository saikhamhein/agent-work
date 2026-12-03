"""Small deployment helpers shared by user installation and system cleanup."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile


def run(command):
    result = subprocess.run([str(value) for value in command], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise RuntimeError(f'{command[0]} failed: {result.stderr[-2000:]}')
    return result.stdout.strip()


def fingerprint(database):
    with contextlib.closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
        version = db.execute('PRAGMA user_version').fetchone()[0]
        if version not in (2, 3):
            raise ValueError('Expected board schema 2 or 3')
        result = {}
        tables = ('sessions', 'projects', 'tasks', 'mappings', 'events', 'idempotency')
        if version == 3:
            tables += ('feedback', 'feedback_comments', 'feedback_votes')
        for table in tables:
            rows = sorted(db.execute('SELECT * FROM ' + table).fetchall(), key=repr)
            result[table] = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
        return result


def replace(path, contents, mode, uid=None, gid=None):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.machine-auth-', delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(contents)
            handle.flush()
            os.chmod(temporary, mode)
            if uid is not None:
                os.chown(temporary, uid, gid)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

