"""Audit log and metric history for the operator console.

Both live in the console's own auth.sqlite (the console-data volume). Nothing here
stores a secret: callers pass short descriptions, and ``clean`` removes anything
that looks like a key as a second line of defence.
"""
import re
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY, at INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '', ok INTEGER NOT NULL DEFAULT 1);
CREATE INDEX IF NOT EXISTS audit_at ON audit(at);
CREATE TABLE IF NOT EXISTS metric_samples (
    id INTEGER PRIMARY KEY, at INTEGER NOT NULL, ok INTEGER NOT NULL,
    requests REAL, tokens REAL, exporter_up REAL, error TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS metric_samples_at ON metric_samples(at);
"""

KEEP_AUDIT_ROWS = 20000
KEEP_SAMPLE_SECONDS = 35 * 86400
MAX_DETAIL = 300

# Filter name -> action prefix. "all" shows everything.
KINDS = {"all": "", "clients": "client.", "keys": "key.", "rules": "policy.",
         "models": "models.", "security": "auth."}

# Router and provider keys, bearer tokens and any long random-looking run.
SECRETISH = re.compile(r"(sr-[A-Za-z0-9_-]{8,}|Bearer\s+\S+|[A-Za-z0-9_-]{32,}|[0-9a-fA-F]{24,})")


def clean(text, limit=MAX_DETAIL):
    text = SECRETISH.sub("[removed]", str(text or ""))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def setup(db):
    db.executescript(SCHEMA)


def record(db, action, target="", detail="", ok=True, actor="jordan", now=None):
    """Append one row. Never raises: a full disk must not block the change being logged."""
    try:
        db.execute("INSERT INTO audit(at,actor,action,target,detail,ok) VALUES(?,?,?,?,?,?)",
                   (int(now if now is not None else time.time()), clean(actor, 40), clean(action, 60),
                    clean(target, 80), clean(detail), 1 if ok else 0))
        db.execute("DELETE FROM audit WHERE id <= (SELECT max(id) FROM audit) - ?", (KEEP_AUDIT_ROWS,))
        return True
    except Exception:  # noqa: BLE001 - logging must never break the request
        return False


def entries(db, kind="all", limit=None, offset=0):
    prefix = KINDS.get(kind, "")
    where, args = ("WHERE action LIKE ?", (prefix + "%",)) if prefix else ("", ())
    total = db.execute(f"SELECT count(*) FROM audit {where}", args).fetchone()[0]
    sql = f"SELECT at,actor,action,target,detail,ok FROM audit {where} ORDER BY id DESC"
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        args += (limit, offset)
    return total, db.execute(sql, args).fetchall()


# ------------------------------------------------------------ metric history
def add_sample(db, result, now=None):
    now = int(now if now is not None else time.time())
    db.execute("INSERT INTO metric_samples(at,ok,requests,tokens,exporter_up,error) VALUES(?,?,?,?,?,?)",
               (now, 1 if result["ok"] else 0, result.get("requests"), result.get("tokens"),
                result.get("up"), "" if result["ok"] else clean(result.get("error"), 120)))
    db.execute("DELETE FROM metric_samples WHERE at<?", (now - KEEP_SAMPLE_SECONDS,))


def last_sample(db, ok=None):
    where = "" if ok is None else "WHERE ok=%d" % (1 if ok else 0)
    return db.execute(f"SELECT at,ok,requests,tokens,exporter_up,error FROM metric_samples {where} ORDER BY id DESC LIMIT 1").fetchone()


def recent_samples(db, limit=8):
    return db.execute("SELECT at,ok,requests,tokens,exporter_up,error FROM metric_samples ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def daily(db, days=14, now=None):
    """Per local day: peak requests and tokens (the counters are 'today' totals), checks and failed checks."""
    now = int(now if now is not None else time.time())
    since = now - days * 86400
    out = {}
    for at, ok, requests, tokens in db.execute("SELECT at,ok,requests,tokens FROM metric_samples WHERE at>=? ORDER BY at", (since,)):
        day = time.strftime("%Y-%m-%d", time.localtime(at))
        row = out.setdefault(day, {"day": day, "requests": None, "tokens": None, "checks": 0, "failed": 0})
        row["checks"] += 1
        if not ok:
            row["failed"] += 1
            continue
        if requests is not None:
            row["requests"] = max(row["requests"] or 0, requests)
        if tokens is not None:
            row["tokens"] = max(row["tokens"] or 0, tokens)
    return [out[k] for k in sorted(out, reverse=True)]


def ago(seconds):
    seconds = max(0, int(seconds))
    if seconds < 90:
        return f"{seconds} s ago"
    if seconds < 5400:
        return f"{seconds // 60} min ago"
    if seconds < 172800:
        return f"{seconds // 3600} h ago"
    return f"{seconds // 86400} days ago"
