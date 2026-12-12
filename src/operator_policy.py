"""Versioned owner policy. The gateway opens the console-owned database read-only."""
import json
import logging
import os
import sqlite3
from contextlib import closing
from pathlib import Path

EMPTY = {"warnings": {}, "rules": []}
TASKS = ("*", "chat", "code", "reasoning", "infra", "long-context")


def path():
    return Path(os.environ.get("OPERATOR_POLICY_DB", "/operator-policy/policy.sqlite"))


def current():
    target = path()
    if not target.is_file():
        return 0, {"warnings": {}, "rules": []}
    with closing(sqlite3.connect(target.as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT id, body FROM revisions ORDER BY id DESC LIMIT 1").fetchone()
    return (row[0], json.loads(row[1])) if row else (0, {"warnings": {}, "rules": []})


def history(limit=20):
    """Newest first: (revision, time it was made). Read only; bodies are not returned."""
    target = path()
    if not target.is_file():
        return []
    with closing(sqlite3.connect(target.as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute("SELECT id, changed FROM revisions ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def effective():
    """A policy-store outage must not interrupt inference or bypass gateway eligibility."""
    try:
        return current()[1]
    except (OSError, sqlite3.Error, ValueError):
        logging.getLogger(__name__).exception("Operator policy unavailable; using gateway defaults")
        return EMPTY


def commit(base, policy, restore=None):
    with closing(sqlite3.connect(path(), isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS revisions(id INTEGER PRIMARY KEY, body TEXT NOT NULL, changed TEXT DEFAULT CURRENT_TIMESTAMP)")
        head = db.execute("SELECT coalesce(max(id),0) FROM revisions").fetchone()[0]
        if base != head:
            raise ValueError("Policy changed. Reload and preview again.")
        if restore is not None:
            if restore == 0:
                policy = EMPTY
            else:
                row = db.execute("SELECT body FROM revisions WHERE id=?", (restore,)).fetchone()
                if not row:
                    raise ValueError("Unknown revision.")
                policy = json.loads(row[0])
        db.execute("INSERT INTO revisions(body) VALUES (?)", (json.dumps(policy),))
        db.commit()
    path().chmod(0o644)


def preference(policy, client, task):
    return next((r["model"] for r in policy["rules"]
                 if r["client"] == client and r["task"] in ("*", task)), None)


def prioritize(candidates, model, held, quality):
    if not candidates or not model:
        return
    first = candidates[0]
    for index, candidate in enumerate(candidates):
        if (candidate.id == model and candidate.lane == first.lane
                and quality(candidate) >= quality(first) and not held(candidate)):
            candidates.insert(0, candidates.pop(index))
            return
