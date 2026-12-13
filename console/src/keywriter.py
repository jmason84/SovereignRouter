"""Provider key writer for the operator console.

The only console component that can touch provider key files. It has no TCP
listener: requests arrive on a Unix socket shared with the console alone.
A key is never returned, echoed or logged; callers see length, a short
fingerprint and the change time.
"""
import hashlib
import json
import os
import socket
import socketserver
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import providers

KEY_DIR = Path(os.environ.get("KEY_DIR", "/keys"))
SOCKET = os.environ.get("KEY_SOCKET", "/run/keywriter/keys.sock")
RELOAD_URL = os.environ.get(
    "RELOAD_URL", "http://sovereign-router-v05-gateway:6075/admin/reload")
PROVIDERS = providers.BUILTIN  # built in; custom providers are added at run time


def known():
    """Built-in providers plus any custom ones added through the console."""
    return providers.known(KEY_DIR)


def usable(key):
    return (isinstance(key, str) and 8 <= len(key) <= 2048 and key.isascii()
            and key.isprintable() and " " not in key)


def paths(provider):
    return KEY_DIR / f"{provider}.key", KEY_DIR / f"{provider}.key.prev"


def write(path, data):
    """Atomic replace, mode 600. The gateway only loads names ending .key."""
    temporary = path.with_name(f".{path.name}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def describe(provider):
    current, previous = paths(provider)
    row = {"provider": provider, "saved": False, "can_undo": previous.exists()}
    try:
        value = current.read_bytes().strip()
        modified = current.stat().st_mtime
    except FileNotFoundError:
        return row
    except OSError:
        row["unreadable"] = True
        return row
    row.update(saved=True, length=len(value), modified=int(modified),
               fingerprint=hashlib.sha256(value).hexdigest()[:8])
    return row


def audit(action, provider):
    entry = describe(provider)
    print(json.dumps({"at": int(time.time()), "action": action, "provider": provider,
                      "fingerprint": entry.get("fingerprint")}), flush=True)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def reload_router(admin_key):
    if not usable(admin_key):
        return {"ok": False, "error": "invalid_admin_key"}
    request = urllib.request.Request(
        RELOAD_URL, data=b"", method="POST",
        headers={"Authorization": "Bearer " + admin_key})
    opener = urllib.request.build_opener(NoRedirect, urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=10) as response:
            models = json.loads(response.read(100_000)).get("models")
    except urllib.error.HTTPError as error:
        return {"ok": False,
                "error": "admin_key_rejected" if error.code == 401 else "router_error"}
    except (OSError, ValueError):
        return {"ok": False, "error": "router_unreachable"}
    return {"ok": True, "models": models}


def add_provider(message):
    """Define a custom OpenAI-compatible provider: a name and an https base URL."""
    name = message.get("name")
    if not providers.valid_name(name) or name in providers.BUILTIN:
        return {"ok": False, "error": "invalid_provider_name"}
    base = providers.check_base_url(message.get("base_url"), resolve=False)  # the console resolves; this container has no egress
    if base is None:
        return {"ok": False, "error": "invalid_base_url"}
    custom = providers.load_custom(KEY_DIR)
    if name in custom and custom[name]["base_url"] != base:
        return {"ok": False, "error": "provider_exists"}
    if name not in custom:
        label = str(message.get("label") or name).strip()[:60] or name
        custom[name] = {"label": label, "base_url": base}
        write(KEY_DIR / "providers.json",
              (json.dumps({"providers": custom}, indent=1) + "\n").encode())
        print(json.dumps({"at": int(time.time()), "action": "provider_add", "provider": name,
                          "base_url": base}), flush=True)
    return {"ok": True, "provider": name, "base_url": base}


def remove_provider(message):
    """Take a provider's key out of service. The key moves to <provider>.key.prev, so "undo" on a built-in
    provider (or saving the same key again) puts it back. A custom provider's definition is dropped only
    when asked (forget), and only once its key is gone."""
    provider = message.get("provider")
    if provider not in known():
        return {"ok": False, "error": "unknown_provider"}
    current, previous = paths(provider)
    if current.exists():
        write(previous, current.read_bytes())
        current.unlink()
    forgot = False
    custom = providers.load_custom(KEY_DIR)
    if message.get("forget") is True and provider in custom:
        del custom[provider]
        write(KEY_DIR / "providers.json", (json.dumps({"providers": custom}, indent=1) + "\n").encode())
        forgot = True
    print(json.dumps({"at": int(time.time()), "action": "provider_remove", "provider": provider,
                      "forgot": forgot}), flush=True)
    return {"ok": True, "provider": provider, "forgot": forgot, "key": describe(provider) if not forgot else None}


def handle(message):
    operation = message.get("op")
    if operation == "ping":
        return {"ok": True}
    if operation == "list":
        custom = providers.load_custom(KEY_DIR)
        return {"ok": True, "keys": [
            {**describe(p), **({"custom": True, "base_url": custom[p]["base_url"],
                               "label": custom[p]["label"]} if p in custom else {})}
            for p in providers.BUILTIN + tuple(sorted(custom))]}
    if operation == "provider_add":
        return add_provider(message)
    if operation == "provider_remove":
        return remove_provider(message)
    if operation == "reload":
        return reload_router(message.get("admin_key"))
    provider = message.get("provider")
    if provider not in known():
        return {"ok": False, "error": "unknown_provider"}
    current, previous = paths(provider)
    if operation == "save":
        key = message.get("key")
        if not usable(key):
            return {"ok": False, "error": "invalid_key"}
        data = key.encode() + b"\n"
        if current.exists():
            old = current.read_bytes()
            if old.strip() == key.encode():
                return {"ok": True, "unchanged": True, "key": describe(provider)}
            write(previous, old)
        write(current, data)
    elif operation == "undo":
        if not previous.exists():
            return {"ok": False, "error": "nothing_to_undo"}
        restored = previous.read_bytes()
        if current.exists():
            write(previous, current.read_bytes())
        else:
            previous.unlink()
        write(current, restored)
    else:
        return {"ok": False, "error": "unknown_operation"}
    audit(operation, provider)
    return {"ok": True, "key": describe(provider)}


class Handler(socketserver.StreamRequestHandler):
    timeout = 15

    def handle(self):
        try:
            message = json.loads(self.rfile.readline(8192))
            if not isinstance(message, dict):
                raise ValueError
            reply = handle(message)
        except ValueError:
            reply = {"ok": False, "error": "bad_request"}
        except OSError as error:
            # errno text only: never the request, which can carry a key.
            print(f"write failed: {error.strerror}", file=sys.stderr, flush=True)
            reply = {"ok": False, "error": "storage_error"}
        self.wfile.write(json.dumps(reply).encode() + b"\n")


def serve():
    Path(SOCKET).unlink(missing_ok=True)
    with socketserver.UnixStreamServer(SOCKET, Handler) as server:
        # The console runs as root without capabilities, so it needs the
        # "other" write bit. Only containers mounting this volume can connect.
        os.chmod(SOCKET, 0o666)
        server.serve_forever()


def ping():
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(3)
        client.connect(SOCKET)
        client.sendall(b'{"op":"ping"}\n')
        return b'"ok": true' in client.recv(100)


if __name__ == "__main__":
    if sys.argv[1:] == ["ping"]:
        sys.exit(0 if ping() else 1)
    serve()
