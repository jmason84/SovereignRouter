"""Client registry writer for the operator console.

The only console component that can change clients.json. Like keywriter it has
no TCP listener: requests arrive on a Unix socket shared with the console.

A raw client key exists in memory only long enough to be returned once, in the
reply to "create" or "rotate". Only its sha256 is stored. Listings show a short
fingerprint of the hash, never the key. Every change first copies the previous
file into a revision directory, so each change can be undone by hand.

The router admin key is used only for calls to the gateway (reload, activity,
test). It comes from the request (typed once by the owner, never stored) or,
if the operator chooses, from a file named by CLIENTWRITER_ADMIN_KEY_FILE.
"""
import hashlib
import json
import os
import re
import secrets
import socketserver
import stat
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from keywriter import PROVIDERS, usable, write

CLIENTS_FILE = Path(os.environ.get("CLIENTS_FILE", "/state/clients.json"))
REVISIONS = Path(os.environ.get("CLIENT_REVISIONS", "/state/clients.revisions"))
SOCKET = os.environ.get("CLIENT_SOCKET", "/run/clientwriter/clients.sock")
GATEWAY = os.environ.get("GATEWAY_URL", "http://sovereign-router-v05-gateway:6075").rstrip("/")
ADMIN_KEY_FILE = os.environ.get("CLIENTWRITER_ADMIN_KEY_FILE", "")
KEEP_REVISIONS = 30
LANES = ("private-free", "public-only-free", "paid", "premium")
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")
KEY_PREFIX = "sr-"
MAX_OVERLAP_MINUTES = 7 * 24 * 60


def sha256(value):
    return hashlib.sha256(value.encode()).hexdigest()


def new_key():
    return KEY_PREFIX + secrets.token_urlsafe(32)


def load():
    return json.loads(CLIENTS_FILE.read_text(encoding="utf-8"))


def save(document):
    """Keep a revision of the file being replaced, then replace it atomically."""
    mode = 0o600
    if CLIENTS_FILE.exists():
        # The gateway must still be able to read the file: keep its mode.
        mode = stat.S_IMODE(CLIENTS_FILE.stat().st_mode)
        REVISIONS.mkdir(parents=True, exist_ok=True)
        # Nanoseconds keep revisions in order even within one second.
        stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime()) + f"-{time.time_ns() % 10**9:09d}"
        write(REVISIONS / f"{stamp}.json", CLIENTS_FILE.read_bytes())
        for old in sorted(REVISIONS.glob("*.json"))[:-KEEP_REVISIONS]:
            old.unlink()
    write(CLIENTS_FILE, (json.dumps(document, indent=2) + "\n").encode())
    os.chmod(CLIENTS_FILE, mode)


def public_view(client):
    """What the console may see: no hashes, only a short fingerprint."""
    now = time.time()
    overlap = client.get("previous_key_expires_at")
    return {
        "id": client["id"],
        "lanes": list(client.get("lanes", [])),
        "premium_allowed": bool(client.get("premium_allowed", False)),
        "daily_target_usd": client.get("daily_target_usd", 1.0),
        "sensitive_cleared_providers": list(client.get("sensitive_cleared_providers", [])),
        "disabled": bool(client.get("disabled", False)),
        "fingerprint": client.get("key_sha256", "")[:8],
        "created_at": client.get("created_at"),
        "rotated_at": client.get("rotated_at"),
        "overlap_until": overlap if overlap and overlap > now else None,
    }


def find(document, client_id):
    for client in document.get("clients", []):
        if client.get("id") == client_id:
            return client
    return None


def validate_policy(message):
    lanes = message.get("lanes")
    if not isinstance(lanes, list) or not lanes or any(lane not in LANES for lane in lanes):
        return None, "invalid_lanes"
    try:
        target = float(message.get("daily_target_usd"))
    except (TypeError, ValueError):
        return None, "invalid_daily_target"
    if not 0 <= target <= 10000:
        return None, "invalid_daily_target"
    cleared = message.get("sensitive_cleared_providers", [])
    if not isinstance(cleared, list) or any(p not in PROVIDERS for p in cleared):
        return None, "invalid_providers"
    return {
        "lanes": [lane for lane in LANES if lane in lanes],
        "premium_allowed": bool(message.get("premium_allowed")),
        "daily_target_usd": target,
        "sensitive_cleared_providers": sorted(set(cleared)),
    }, None


def admin_key(message):
    key = message.get("admin_key")
    if not key and ADMIN_KEY_FILE:
        try:
            key = Path(ADMIN_KEY_FILE).read_text().strip()
        except OSError:
            key = None
    return key if usable(key) else None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def gateway(method, path, key, body=None, headers=None):
    """One authenticated call to the gateway. Returns (ok, payload_or_error)."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        GATEWAY + path, data=data, method=method,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                 **(headers or {})})
    opener = urllib.request.build_opener(NoRedirect, urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=10) as response:
            return True, json.loads(response.read(500_000))
    except urllib.error.HTTPError as error:
        return False, "admin_key_rejected" if error.code == 401 else f"router_http_{error.code}"
    except (OSError, ValueError):
        return False, "router_unreachable"


def apply_now(message):
    """Ask the gateway to reload clients. Never fails the change itself."""
    key = admin_key(message)
    if not key:
        return {"applied": False, "reason": "admin_key_needed"}
    ok, result = gateway("POST", "/admin/reload", key, body={})
    return {"applied": True} if ok else {"applied": False, "reason": result}


def audit(action, client_id, extra=None):
    print(json.dumps({"at": int(time.time()), "action": action, "client": client_id,
                      **(extra or {})}), flush=True)


def change(message, action, mutate):
    client_id = message.get("id")
    if not isinstance(client_id, str):
        return {"ok": False, "error": "unknown_client"}
    document = load()
    client = find(document, client_id)
    if client is None:
        return {"ok": False, "error": "unknown_client"}
    extra = mutate(document, client)
    if isinstance(extra, str):
        return {"ok": False, "error": extra}
    save(document)
    audit(action, client_id)
    return {"ok": True, "client": public_view(client) if client in document["clients"] else None,
            "reload": apply_now(message), **(extra or {})}


def op_create(message):
    client_id = message.get("id")
    if not isinstance(client_id, str) or not ID_PATTERN.match(client_id):
        return {"ok": False, "error": "invalid_id"}
    policy, error = validate_policy(message)
    if error:
        return {"ok": False, "error": error}
    document = load()
    if find(document, client_id):
        return {"ok": False, "error": "id_taken"}
    key = new_key()
    client = {"id": client_id, "key_sha256": sha256(key), "default_data_class": "internal",
              **policy, "created_at": int(time.time())}
    document.setdefault("clients", []).append(client)
    save(document)
    audit("create", client_id)
    return {"ok": True, "key": key, "client": public_view(client), "reload": apply_now(message)}


def op_rotate(message):
    try:
        overlap = int(message.get("overlap_minutes", 0))
    except (TypeError, ValueError):
        return {"ok": False, "error": "invalid_overlap"}
    if not 0 <= overlap <= MAX_OVERLAP_MINUTES:
        return {"ok": False, "error": "invalid_overlap"}
    key = new_key()

    def mutate(document, client):
        now = int(time.time())
        if overlap:
            client["previous_key_sha256"] = client["key_sha256"]
            client["previous_key_expires_at"] = now + overlap * 60
        else:
            client.pop("previous_key_sha256", None)
            client.pop("previous_key_expires_at", None)
        client["key_sha256"] = sha256(key)
        client["rotated_at"] = now

    reply = change(message, "rotate", mutate)
    if reply["ok"]:
        reply["key"] = key
    return reply


def op_disable(message, disabled):
    def mutate(document, client):
        client["disabled"] = disabled
        if disabled:  # a disabled client has no grace period left either
            client.pop("previous_key_sha256", None)
            client.pop("previous_key_expires_at", None)
    return change(message, "disable" if disabled else "enable", mutate)


def op_delete(message):
    if message.get("confirm") != message.get("id"):
        return {"ok": False, "error": "confirmation_mismatch"}

    def mutate(document, client):
        document["clients"].remove(client)

    return change(message, "delete", mutate)


def op_activity(message):
    key = admin_key(message)
    if not key:
        return {"ok": False, "error": "admin_key_needed"}
    ok, result = gateway("GET", "/admin/clients", key)
    return {"ok": True, "activity": result.get("clients", {})} if ok else {"ok": False, "error": result}


def op_test(message):
    key = admin_key(message)
    if not key:
        return {"ok": False, "error": "admin_key_needed"}
    client_id = message.get("id")
    if not isinstance(client_id, str) or not find(load(), client_id):
        return {"ok": False, "error": "unknown_client"}
    # /v1/shadow decides a route and calls no model, so a test costs nothing.
    body = {"model": "auto", "messages": [{"role": "user", "content": "Connection test."}]}
    ok, result = gateway("POST", "/v1/shadow", key, body, {"X-Sovereign-As-Client": client_id})
    if not ok:
        return {"ok": False, "error": result}
    return {"ok": True, "decision": result}


def handle(message):
    operation = message.get("op")
    if operation == "ping":
        return {"ok": True}
    if operation == "list":
        return {"ok": True, "clients": [public_view(c) for c in load().get("clients", [])]}
    handlers = {
        "create": op_create, "rotate": op_rotate, "delete": op_delete,
        "disable": lambda m: op_disable(m, True), "enable": lambda m: op_disable(m, False),
        "activity": op_activity, "test": op_test,
        "reload": lambda m: {"ok": True, "reload": apply_now(m)},
    }
    if operation in handlers:
        return handlers[operation](message)
    return {"ok": False, "error": "unknown_operation"}


class Handler(socketserver.StreamRequestHandler):
    timeout = 20

    def handle(self):
        try:
            message = json.loads(self.rfile.readline(16384))
            if not isinstance(message, dict):
                raise ValueError
            reply = handle(message)
        except (ValueError, KeyError):
            reply = {"ok": False, "error": "bad_request"}
        except OSError as error:
            # errno text only: never the request, which can carry an admin key.
            print(f"write failed: {error.strerror}", file=sys.stderr, flush=True)
            reply = {"ok": False, "error": "storage_error"}
        self.wfile.write(json.dumps(reply).encode() + b"\n")


def serve():
    Path(SOCKET).unlink(missing_ok=True)
    with socketserver.UnixStreamServer(SOCKET, Handler) as server:
        os.chmod(SOCKET, 0o666)
        server.serve_forever()


def ping():
    import socket
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(3)
        client.connect(SOCKET)
        client.sendall(b'{"op":"ping"}\n')
        return b'"ok": true' in client.recv(100)


if __name__ == "__main__":
    if sys.argv[1:] == ["ping"]:
        sys.exit(0 if ping() else 1)
    serve()
