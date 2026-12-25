"""Sovereign Router operator console.

Reads the router inventory read-only. The one thing it can change on the router
is a provider key, and only through the separate key writer (keywriter.py).
"""
import asyncio
import base64
import contextlib
import hashlib
import hmac
import html
import json
import logging
import os
import re
import secrets
import socket
import sqlite3
import struct
import time
from urllib.error import HTTPError, URLError
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, PlainTextResponse

import providers as provider_defs
from kinds import CATALOG_NAMES, KINDS, fetch_catalog, model_kind, test_cost
import auditlog
from openrouter_catalog import CATALOG_ONLY_LABELS, catalog_only_reason

# Leaf 04: capability badge constants for probe results
BADGE_TOOL_PROVEN = "Tool-Proven"
BADGE_SLOW_DRIBBLER = "Slow Dribbler"
BADGE_REASONING_LEAK = "Reasoning Leak"
BADGES = {
    "tool_proven": BADGE_TOOL_PROVEN,
    "slow_dribbler": BADGE_SLOW_DRIBBLER,
    "reasoning_leak": BADGE_REASONING_LEAK,
}
SECRETS_DIR = Path(os.environ.get("SECRETS_DIR", "/secrets"))
WIZARD_ENV_SAFE = True

os.umask(0o077)
data = Path(os.environ.get("UI_DATA", "/data"))
# All access is from the one event loop thread, which need not be the importing one.
db = sqlite3.connect(data / "auth.sqlite", isolation_level=None, check_same_thread=False)
db.executescript("""
CREATE TABLE IF NOT EXISTS account (id INTEGER PRIMARY KEY, salt BLOB, digest BLOB);
CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, csrf TEXT, created INTEGER, seen INTEGER);
CREATE TABLE IF NOT EXISTS failures (at INTEGER);
CREATE TABLE IF NOT EXISTS confirm_failures (at INTEGER);
CREATE TABLE IF NOT EXISTS totp (id INTEGER PRIMARY KEY CHECK(id=1), secret TEXT, enabled INTEGER, last_step INTEGER);
CREATE TABLE IF NOT EXISTS recovery (hash TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS viewer (id INTEGER PRIMARY KEY CHECK(id=1), salt BLOB, digest BLOB);
""")
with contextlib.suppress(sqlite3.OperationalError):
    db.execute("ALTER TABLE sessions ADD COLUMN role TEXT DEFAULT 'owner'")
auditlog.setup(db)
def digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=1, maxmem=64*1024**2)

if not db.execute("SELECT 1 FROM account").fetchone():
    password_file = data / "initial-password"
    if not password_file.exists():
        password_file.write_text(secrets.token_urlsafe(30))
    salt = os.urandom(16)
    db.execute("INSERT INTO account VALUES(1,?,?)", (salt, digest(password_file.read_text().strip(), salt)))

SAMPLE_EVERY=int(os.environ.get("METRICS_SAMPLE_SECONDS","300"))
@contextlib.asynccontextmanager
async def lifespan(_app):
    """Keep a metrics reading every few minutes so the dashboard has history, even if nobody opens it."""
    async def loop():
        while True:
            await asyncio.sleep(SAMPLE_EVERY)
            try:
                await asyncio.to_thread(sample_metrics,True)
            except Exception:  # noqa: BLE001 - the sampler must keep running
                pass
    task=asyncio.create_task(loop()) if SAMPLE_EVERY>0 else None
    try:
        yield
    finally:
        if task:task.cancel()

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
origin = "https://router.launchcollective.org"
cookie = "__Host-router"
CONSOLE_ACCOUNT = "jordan"
def page(title, content, status=200, refresh=None):
    reload=f'<meta http-equiv="refresh" content="{int(refresh)}">' if refresh else ''
    bar=strip=''
    if content.startswith('<nav'):
        bar,content=content.split('</nav>',1)
        bar+='</nav>'
        strip=status_strip()
    return HTMLResponse(f"""<!doctype html><html lang=en><meta charset=utf-8>{reload}
<meta name=viewport content="width=device-width,initial-scale=1"><title>{title} | Sovereign Router</title>
<style>:root{{color-scheme:dark;--bg:#0d151a;--panel:#18252c;--line:#35464e;--mint:#a1e3c9;--text:#eff5f3;--soft:#b4c6ca}}*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:1rem/1.55 Inter,system-ui,sans-serif}}header{{border-bottom:1px solid var(--line);padding:.6rem max(2vw,1rem);display:flex;flex-wrap:wrap;align-items:center;gap:.4rem 1.5rem;position:sticky;top:0;background:var(--bg);z-index:5}}.brand{{font-weight:700;letter-spacing:.02em;white-space:nowrap}}.brand small{{margin-left:.8rem;color:var(--soft);font-weight:400}}main{{max-width:86rem;margin:auto;padding:clamp(1rem,3vw,2.5rem)}}h1{{font-size:clamp(1.5rem,3vw,2.1rem);letter-spacing:-.03em;line-height:1.2;margin:0 0 1.2rem}}h2{{margin-top:2rem;letter-spacing:-.025em}}nav{{display:flex;flex-wrap:wrap;gap:.2rem 1.2rem;align-items:center}}nav .g{{display:flex;align-items:center;gap:.15rem}}nav .g>span{{font-size:.7rem;text-transform:uppercase;letter-spacing:.08em;color:var(--soft);opacity:.75;margin-right:.35rem}}nav a{{padding:.35rem .6rem;text-decoration:none;border-radius:.45rem;color:var(--soft);white-space:nowrap}}nav a:hover,nav a[aria-current]{{background:#2c4148;color:white}}a{{color:var(--mint);text-underline-offset:.2em}}a:focus-visible,input:focus-visible,button:focus-visible,select:focus-visible{{outline:3px solid #ffd886;outline-offset:3px}}.metrics,.actions{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,14rem),1fr));gap:1rem}}.metrics>div,.actions a{{background:var(--panel);border:1px solid var(--line);border-radius:.75rem;padding:1.2rem}}.metrics dt,.actions span,small{{color:var(--soft)}}.metrics dd{{font-size:clamp(1.6rem,3vw,2.4rem);font-weight:650;letter-spacing:-.04em;margin:.35rem 0 0;font-variant-numeric:tabular-nums}}.actions a{{display:grid;text-decoration:none}}.actions a:hover{{border-color:var(--mint)}}.actions span{{font-size:.9rem}}.scroll{{overflow:auto;border:1px solid var(--line);border-radius:.65rem}}table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}th,td{{text-align:left;padding:.65rem .9rem;border-bottom:1px solid var(--line)}}th{{background:var(--panel);color:var(--soft)}}label{{display:block}}input,button,select{{max-width:100%;font:inherit;border:1px solid var(--line);border-radius:.4rem;padding:.5rem .75rem;background:var(--panel);color:var(--text)}}input{{display:block;margin:.25rem 0 .8rem}}input[type=checkbox]{{display:inline}}button{{cursor:pointer;background:var(--mint);color:#11231e;font-weight:650}}form{{margin:1rem 0}}form[action="/login"]{{max-width:25rem;padding:1.5rem;border:1px solid var(--line);border-radius:.75rem;background:var(--panel)}}form[action="/login"] input{{width:100%}}thead th{{position:sticky;top:0}}.scroll{{max-height:75vh}}.status{{display:flex;flex-wrap:wrap;gap:.3rem 1.4rem;padding:.4rem max(2vw,1rem);border-bottom:1px solid var(--line);background:#101b21;font-size:.85rem;color:var(--soft)}}.status b{{color:var(--text);font-weight:600}}.dot{{display:inline-block;width:.6rem;height:.6rem;border-radius:50%;margin-right:.4rem;background:#888}}.dot.ok{{background:#6fdc9f}}.dot.bad{{background:#ff7a7a}}.dot.warn{{background:#ffd886}}.locked{{border:1px solid var(--line);border-left:4px solid var(--mint);border-radius:.5rem;padding:.8rem 1.2rem;background:var(--panel)}}.locked li{{margin:.3rem 0}}.pager{{display:flex;gap:1rem;align-items:center;margin:.8rem 0}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,18rem),1fr));gap:1rem;margin:1rem 0}}.cards>div,.cards>a{{background:var(--panel);border:1px solid var(--line);border-radius:.75rem;padding:1rem 1.2rem;text-decoration:none;color:var(--text)}}.cards>a:hover{{border-color:var(--mint)}}.cards b{{display:block;font-size:1.5rem;letter-spacing:-.03em}}.cards span{{color:var(--soft);font-size:.9rem}}.empty{{color:var(--soft);padding:1rem}}.alert{{border:1px solid #ff7a7a;border-left:4px solid #ff7a7a;border-radius:.5rem;padding:.8rem 1.2rem;margin:0 0 1rem;background:#2a1a1d}}.filters{{display:flex;flex-wrap:wrap;gap:.8rem 1rem;align-items:end}}.filters label{{display:grid;gap:.25rem}}.filters input{{margin:0}}.login{{display:grid;place-items:center;min-height:60vh}}.login h1{{text-align:center}}.login form{{width:100%}}nav input.mt,nav .burger{{display:none}}nav .groups{{display:flex;flex-wrap:wrap;gap:.2rem 1.2rem;align-items:center}}@media(max-width:60rem){{header{{position:static}}.brand small{{font-size:.8rem}}nav{{display:block;width:100%}}nav .burger{{display:inline-block;padding:.45rem .9rem;border:1px solid var(--line);border-radius:.45rem;background:var(--panel);cursor:pointer}}nav input.mt{{display:block;position:absolute;opacity:0;width:1px;height:1px}}.mt:focus-visible+.burger{{outline:3px solid #ffd886;outline-offset:3px}}nav .groups{{display:none;flex-direction:column;align-items:stretch;margin-top:.5rem;gap:.6rem}}.mt:checked~.groups{{display:flex}}nav .g{{flex-wrap:wrap}}nav a{{padding:.6rem .8rem}}}}.badge{{display:inline-block;margin-left:.4rem;padding:0 .5rem;border:1px solid var(--line);border-radius:1rem;font-size:.75rem;white-space:nowrap}}.badge.ok{{border-color:#6fdc9f;color:#6fdc9f}}.badge.warn{{border-color:#ffd886;color:#ffd886}}.badge.bad{{border-color:#ff7a7a;color:#ff7a7a}}.bar{{height:.6rem;border:1px solid var(--line);border-radius:.4rem;background:var(--panel);overflow:hidden}}.bar i{{display:block;height:100%;background:var(--mint)}}</style>
<header><div class=brand>Sovereign Router<small>Launch Collective</small></div>{bar}</header>{strip}<main><h1>{title}</h1>{content}</main></html>""",status)

HEALTH={'at':0,'data':None}
def fetch_health():
    try:
        with urllib.request.urlopen(os.environ.get('HEALTH_URL','http://192.168.0.166:6075/health'),timeout=2) as response:
            HEALTH['data']=json.loads(response.read(1_000_000))
    except (OSError,ValueError):
        HEALTH['data']=None
    HEALTH['at']=time.monotonic()

def status_strip():
    """Always-visible status (GUI-SPEC section 1), from the gateway /health. Shows nothing it cannot read."""
    h=HEALTH['data']
    if not h:
        return '<div class=status role=status><span><i class="dot bad"></i><b>Gateway unreachable</b> from the console</span><span>Daily targets alert; they never block a request.</span></div>'
    chain=h.get('alert_chain',{}) or {}
    since=chain.get('seconds_since_poll')
    chain_ok=chain.get('status')=='ok'
    age='no poll yet' if since is None else (f'{int(since//60)} min ago' if since>=60 else f'{int(since)} s ago')
    em=h.get('emergency_paid_lane_switch',{}) or {}
    emergency='tripped' if em.get('tripped') else ('warning only' if em.get('warn_only') else ('armed' if em.get('enabled') else 'off'))
    resting=(h.get('breaker',{}) or {}).get('resting_entries')
    parts=[f'<span><i class="dot ok"></i><b>Gateway {escape(h.get("version","?"))}</b> {escape(h.get("status","ok"))}</span>',
           f'<span><i class="dot {"ok" if chain_ok else "bad"}"></i>Alert chain: last poll <b>{age}</b>{"" if chain_ok else " (stale)"}</span>',
           f'<span><i class="dot {"bad" if em.get("tripped") else "ok"}"></i>Emergency level: <b>{emergency}</b></span>',
           f'<span>Routes: <b>{h.get("registry_models","?")}</b>'+(f', resting: <b>{resting}</b>' if resting is not None else '')+'</span>',
           '<span>Daily targets alert; they never block a request.</span>']
    return '<div class=status role=status>'+''.join(parts)+'</div>'

@app.middleware("http")
async def headers(req, call):
    if req.url.path not in ('/login','/logout') and req.cookies.get(cookie) and time.monotonic()-HEALTH['at']>10 and session(req)[1]:
        await asyncio.to_thread(fetch_health)
    if req.method=="POST" and req.url.path not in ("/login","/logout") and req.cookies.get(cookie) and session_role(req)=="viewer":
        auditlog.record(db,"auth.viewer_blocked",req.url.path[:60],"A read-only viewer tried to change something",ok=False,actor="viewer")
        return PlainTextResponse("This sign-in is read-only.",403)
    resp = await call(req)
    resp.headers.update({"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Referrer-Policy":"same-origin","Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"})
    return resp

def session(req):
    now = int(time.time())
    db.execute("DELETE FROM sessions WHERE seen<? OR created<?",(now-1800,now-43200))
    key = hashlib.sha256(req.cookies.get(cookie,"").encode()).hexdigest()
    row = db.execute("SELECT csrf FROM sessions WHERE id=?",(key,)).fetchone()
    if row:
        db.execute("UPDATE sessions SET seen=? WHERE id=?",(now,key))
    return key,row

def session_role(req):
    key=hashlib.sha256(req.cookies.get(cookie,"").encode()).hexdigest()
    row=db.execute("SELECT role FROM sessions WHERE id=?",(key,)).fetchone()
    return (row[0] or 'owner') if row else None

# ---- two-step sign-in (TOTP, RFC 6238: SHA-1, 6 digits, 30 s) with one-time recovery codes
def totp_at(secret,step):
    mac=hmac.new(base64.b32decode(secret),struct.pack('>Q',step),'sha1').digest()
    offset=mac[-1]&15
    return f'{(struct.unpack(">I",mac[offset:offset+4])[0]&0x7fffffff)%1_000_000:06d}'

def totp_enabled():
    row=db.execute("SELECT enabled FROM totp WHERE id=1").fetchone()
    return bool(row and row[0])

def check_totp(code,pending=False,consume=True):
    """True when code is a current code that has not been used. A used step is never accepted again."""
    row=db.execute("SELECT secret,enabled,last_step FROM totp WHERE id=1").fetchone()
    if not row or bool(row[1])==pending or not re.fullmatch(r'\d{6}',(code or '').strip()):return False
    now_step=int(time.time())//30
    for step in (now_step,now_step-1,now_step+1):
        if step>(row[2] or 0) and hmac.compare_digest(totp_at(row[0],step),code.strip()):
            if consume:db.execute("UPDATE totp SET last_step=? WHERE id=1",(step,))
            return True
    return False

def recovery_hash(code):
    return hashlib.sha256(re.sub(r'[^0-9a-f]','',(code or '').lower()).encode()).hexdigest()

def use_code(code):
    """An authenticator code, or an unused recovery code (spent on use)."""
    if check_totp(code):return True
    cleaned=re.sub(r'[^0-9a-f]','',(code or '').lower())
    if len(cleaned)==10 and db.execute("DELETE FROM recovery WHERE hash=?",(recovery_hash(code),)).rowcount:
        auditlog.record(db,'auth.recovery_code_used','jordan','A recovery code was used to sign in; it cannot be used again.')
        return True
    return False

async def form(req):
    if req.headers.get("origin") != origin or req.headers.get("content-type","").split(";")[0] != "application/x-www-form-urlencoded":
        return {}
    body = bytearray()
    async for chunk in req.stream():
        if len(body)+len(chunk)>8192:
            return {}
        body.extend(chunk)
    return {k:v[0] for k,v in parse_qs(body.decode(errors="replace")).items()}

@app.get("/login")
def login_form():
    return page("Sign in",'<div class=login><form method=post action="/login"><label>Username<input name=username autocomplete=username required></label><label>Password<input type=password name=password autocomplete=current-password required></label><label>Authentication code <small>(only if two-step sign-in is on)</small><input name=code autocomplete=one-time-code inputmode=numeric></label><button>Sign in</button></form></div>')

@app.post("/login")
async def login(req:Request):
    values = await form(req)
    if not values:
        return PlainTextResponse("Invalid form",403)
    now=int(time.time())
    db.execute("DELETE FROM failures WHERE at<?",(now-300,))
    if db.execute("SELECT count(*) FROM failures").fetchone()[0]>=10:
        return PlainTextResponse("Try again in five minutes",429)
    username=values.get("username")
    role='owner' if username==CONSOLE_ACCOUNT else 'viewer' if username=="viewer" else None
    table_row=db.execute("SELECT salt,digest FROM account").fetchone() if role=='owner' else db.execute("SELECT salt,digest FROM viewer").fetchone() if role=='viewer' else None
    salt,expected=table_row if table_row else (b'\0'*16,b'\0'*64)
    password_ok=hmac.compare_digest(digest(values.get("password",""),salt),expected) and table_row is not None
    code_ok=True
    if password_ok and role=='owner' and totp_enabled():
        code_ok=use_code(values.get("code",""))
    if not password_ok or not code_ok:
        db.execute("INSERT INTO failures VALUES(?)",(now,))
        auditlog.record(db,"auth.sign_in_failed",detail="Wrong username or password" if not password_ok else "Wrong or missing authentication code",ok=False,actor="unknown")
        return page("Sign-in failed",'<a href="/login">Try again</a>',401)
    token=secrets.token_urlsafe(32)
    db.execute("INSERT INTO sessions(id,csrf,created,seen,role) VALUES(?,?,?,?,?)",(hashlib.sha256(token.encode()).hexdigest(),secrets.token_urlsafe(32),now,now,role))
    auditlog.record(db,"auth.sign_in",detail="Read-only viewer signed in" if role=='viewer' else "",actor=role if role=='viewer' else "jordan")
    resp=RedirectResponse("/",303)
    resp.set_cookie(cookie,token,max_age=43200,secure=True,httponly=True,samesite="strict",path="/")
    return resp

METRICS_URL_DEFAULT="http://192.168.0.166:9465/metrics"
METRIC_LABELS={"sovereign_requests_today":"requests","sovereign_tokens_today":"tokens","sovereign_exporter_up":"up"}

def read_metrics():
    """One reading of the metrics exporter: {'ok':True,requests,tokens,up} or {'ok':False,'error':reason}.
    The reason is written for the operator and never contains the address."""
    try:
        with urllib.request.urlopen(os.environ.get("METRICS_URL",METRICS_URL_DEFAULT),timeout=5) as response:
            lines=response.read(4*1024*1024).decode().splitlines()
    except HTTPError as exc:
        return {"ok":False,"error":f"The metrics exporter answered with HTTP {exc.code}."}
    except (TimeoutError,socket.timeout):
        return {"ok":False,"error":"The metrics exporter did not answer within 5 seconds."}
    except URLError as exc:
        if isinstance(exc.reason,(TimeoutError,socket.timeout)):
            return {"ok":False,"error":"The metrics exporter did not answer within 5 seconds."}
        return {"ok":False,"error":"The console could not connect to the metrics exporter (connection refused or host unreachable)."}
    except OSError:
        return {"ok":False,"error":"The console could not connect to the metrics exporter (connection refused or host unreachable)."}
    except ValueError:
        return {"ok":False,"error":"The metrics exporter sent a reply that is not text."}
    values={}
    try:
        for line in lines:
            parts=line.rsplit(None,1)
            if len(parts)!=2:
                continue
            name=parts[0].split("{",1)[0]
            if name in METRIC_LABELS:
                values[METRIC_LABELS[name]]=values.get(METRIC_LABELS[name],0)+float(parts[1])
    except ValueError:
        return {"ok":False,"error":"The metrics exporter sent numbers the console could not read."}
    if "requests" not in values and "tokens" not in values:
        return {"ok":False,"error":"The exporter answered but has no request or token counters."}
    if values.get("up")==0:
        return {"ok":False,"error":"The exporter reports that it is offline.","requests":values.get("requests"),"tokens":values.get("tokens"),"up":0}
    return {"ok":True,**values}

SAMPLE_GAP=60
def sample_metrics(force=False):
    """Read the exporter and keep the reading. At most one a minute unless forced."""
    last=auditlog.last_sample(db)
    if last and not force and time.time()-last[0]<SAMPLE_GAP:
        return None
    result=read_metrics()
    auditlog.add_sample(db,result)
    return result

def count(value):
    return "—" if value is None else f"{value:,.0f}"

def metrics_panel(fresh):
    """Cards plus history. When the exporter is down: a plain error, the last good reading and the history."""
    now=time.time()
    good=auditlog.last_sample(db,ok=True)
    if fresh and fresh["ok"]:
        cards=[("Requests today",count(fresh.get("requests")),"live"),("Tokens today",count(fresh.get("tokens")),"live"),
               ("Metrics exporter","Online" if fresh.get("up",1)==1 else "Offline","live")]
        top=""
    else:
        reason=(fresh or {}).get("error") or "The metrics source did not answer."
        if good:
            since=f"Showing the last good reading, taken {auditlog.ago(now-good[0])} ({when(good[0])})."
            cards=[("Requests today",count(good[2]),"last good reading"),("Tokens today",count(good[3]),"last good reading"),("Metrics exporter","Not responding","now")]
        else:
            since="No reading has ever succeeded, so there is nothing to show yet."
            cards=[("Requests today","—","no data"),("Tokens today","—","no data"),("Metrics exporter","Not responding","now")]
        top=(f'<div class=alert role=alert><b>Metrics are unavailable.</b> {escape(reason)} {escape(since)} '
             'Routing is not affected: the exporter only feeds this page and Grafana. '
             'Check that the exporter is running on VM103 (port 9465) and that this console can reach it.</div>')
    cells=''.join(f'<div><dt>{escape(t)}</dt><dd>{escape(v)}</dd><small>{escape(n)}</small></div>' for t,v,n in cards)
    return top+'<dl class="metrics">'+cells+'</dl>'+history_panel()

def history_panel():
    days=auditlog.daily(db)
    recent=auditlog.recent_samples(db)
    if not days:
        return '<h2>History</h2><p class=empty>No history yet. The console records the router counters every 5 minutes and each time this page loads, so a chart appears after the first readings.</p>'
    peaks=[d["requests"] or 0 for d in days]
    top=max(peaks) or 1
    width=max(len(days),1)*28
    bars=''.join(f'<rect x="{i*28+4}" y="{60-int(60*(d["requests"] or 0)/top)}" width="20" height="{int(60*(d["requests"] or 0)/top)}" fill="#a1e3c9"><title>{escape(d["day"])}: {count(d["requests"])} requests</title></rect>'
                 for i,d in enumerate(reversed(days)))
    chart=f'<svg role=img aria-label="Requests per day, oldest to newest" viewBox="0 0 {width} 64" width="{width}" height="64" style="max-width:100%">{bars}</svg>'
    rows=[(d["day"],count(d["requests"]),count(d["tokens"]),d["checks"],d["failed"] or "none") for d in days]
    checks=[(when(at),"Reading taken" if ok else "Failed",count(req) if ok else "—",count(tok) if ok else "—",err or "") for at,ok,req,tok,up,err in recent]
    return ('<h2>History</h2><p>Highest "today" counter seen on each day (the console records readings, so a day with few readings may read low).</p>'
            +chart+table(['Day','Requests','Tokens','Readings','Failed readings'],rows)
            +'<h2>Recent readings</h2>'+table(['Time','Result','Requests today','Tokens today','Reason'],checks))

@app.get("/")
async def dashboard(req:Request):
    _,row=session(req)
    if not row:
        return RedirectResponse("/login",303)
    fresh=await asyncio.to_thread(sample_metrics)
    if fresh is None:
        last=auditlog.last_sample(db)
        fresh={"ok":bool(last[1]),"requests":last[2],"tokens":last[3],"up":last[4],"error":last[5]} if last else None
    content=metrics_panel(fresh)
    return page("Dashboard",nav("/")+await setup_card()+content+health_cards()+attention()+overview_actions()+f'<form method=post action=/logout><input type=hidden name=csrf value="{row[0]}"><button>Sign out</button></form>')

@app.post("/logout")
async def logout(req:Request):
    key,row=session(req)
    fields=await form(req)
    if not row or not hmac.compare_digest(row[0],fields.get("csrf","")):
        return PlainTextResponse("Invalid form",403)
    db.execute("DELETE FROM sessions WHERE id=?",(key,))
    resp=RedirectResponse("/login",303)
    resp.delete_cookie(cookie,secure=True,httponly=True,samesite="strict")
    return resp

from collections import Counter
import asyncio

def health_cards():
    h=HEALTH['data']
    if not h:return ''
    side=(h.get('classifier_sidecar') or {})
    side=side.get('status',side.get('ok','unknown')) if isinstance(side,dict) else side
    cards=[('Classifier sidecar',escape(str(side))),('Registered clients',str(len(h.get('clients',[])))),
           ('Sensitivity detectors','log only' if h.get('sensitivity_log_only') else 'enforcing'),
           ('Breaker','enforcing' if (h.get('breaker') or {}).get('enforced') else 'observing')]
    return '<h2>Router health</h2><div class=cards>'+''.join(f'<div><span>{t}</span><b>{v}</b></div>' for t,v in cards)+'</div>'

def attention():
    """Cards for things that need the operator. Each card links to where to act."""
    today=time.strftime('%Y-%m-%d')
    try:models=inventory('registry')
    except (OSError,ValueError,KeyError):models=[]
    enabled=[m for m in models if m.get('enabled',True)]
    stale=[m for m in enabled if m.get('verified_until') and m['verified_until']<today]
    asked={a['key'] for a in keeper_file(APPROVALS,[])}
    waiting=[c for c in keeper_file(KEEPER_DATA/'queue.json',[]) if c['key'] not in asked]
    cards=[('/approvals',len(waiting),'Paid models awaiting approval','Review and approve them for testing.'),
           ('/models',len(stale),'Routes past their verified-until date','These are skipped by routing until re-tested.'),
           ('/models',f'{len(enabled)} of {len(models)}','Routes enabled','Browse every route and its price.')]
    return '<h2>Needs attention</h2><div class=cards>'+''.join(f'<a href="{u}"><b>{n}</b>{t}<br><span>{d}</span></a>' for u,n,t,d in cards)+'</div>'

def overview_actions():
    destinations = [
        ("/review", "Review routes", "Inspect discovered models and account-access evidence."),
        ("/pricing", "Estimate request cost", "Compare model prices for an input and output token budget."),
        ("/observability", "Investigate traffic", "Open monitoring for router requests and token usage."),
    ]
    links = "".join(f'<a href="{url}"><strong>{title}</strong><span>{detail}</span></a>'
                    for url, title, detail in destinations)
    return '<h2>Operator tools</h2><div class="actions">' + links + '</div>'

NAV_GROUPS=(
    ('Monitor',(('/','Dashboard'),('/health','Health'),('/alerts','Alerts'),('/traces','Traces'),('/changes','Changes'),('/observability','Observability'))),
    ('Routing',(('/providers','Providers'),('/models','Models'),('/policy','Rules'),('/pricing','Pricing'),('/review','Route review'),('/approvals','Awaiting approval'))),
    ('Access',(('/clients','Clients'),)),
    ('System',(('/settings','Settings'),('/backup','Backup'),('/capabilities','Capabilities'),('/help','Help'))),
)

def nav(current=None):
    """Grouped navigation: Monitor, Routing, Access, System. Below 60rem it collapses to a Menu button
    (a CSS-only checkbox, because the console's CSP allows no scripts)."""
    def link(url, label):
        active = ' aria-current="page"' if url == current else ''
        return f'<a href="{url}"{active}>{label}</a>'
    groups=''.join(f'<div class=g><span>{name}</span>'+''.join(link(u,l) for u,l in items)+'</div>' for name,items in NAV_GROUPS)
    return ('<nav aria-label="Main"><input type=checkbox id=menu-toggle class=mt aria-label="Show the menu">'
            '<label for=menu-toggle class=burger>Menu</label><div class=groups>'+groups+'</div></nav>')

def escape(value):
    return html.escape(str(value),quote=True)

class Markup(str):
    """HTML built by this module from escaped values; table() inserts it as it is."""

def badges(m):
    """Capability badges for a route, from its measured probe block."""
    probe=m.get('probe')
    if not isinstance(probe,dict):return ''
    marks=(('tool_call_ok','tool_proven','ok'),('slow_dribbler','slow_dribbler','warn'),('reasoning_leak','reasoning_leak','bad'))
    return ''.join(f'<span class="badge {tone}">{BADGES[name]}</span>' for field,name,tone in marks if probe.get(field) is True)

def table(headers,rows,empty='Nothing to show yet. It will appear here once there is something to list.'):
    if not rows:return f'<p class=empty>{escape(empty)}</p>'
    return '<div class=scroll><table><thead><tr>'+''.join(f'<th>{escape(x)}</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join(f'<td>{x if isinstance(x,Markup) else escape(x)}</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table></div>'

PER_PAGE=50
def paged(rows,p,params):
    """Return (rows for page p, pager html). params are the other query values to keep."""
    pages=max(1,-(-len(rows)//PER_PAGE))
    p=min(max(p,1),pages)
    keep=''.join(f'&{k}={html.escape(urllib.parse.quote(str(v)),quote=True)}' for k,v in params.items() if v not in ('',None))
    prev=f'<a href="?p={p-1}{keep}">Previous</a>' if p>1 else ''
    nxt=f'<a href="?p={p+1}{keep}">Next</a>' if p<pages else ''
    pager=f'<div class=pager>{prev}<span>Page {p} of {pages}</span>{nxt}</div>' if pages>1 else ''
    return rows[(p-1)*PER_PAGE:p*PER_PAGE],pager

def inventory(name):
    if name=='clients':
        # clients.json is replaced atomically by the client writer, which leaves a
        # single-file bind mount pointing at the old file, so ask the writer first.
        listed=clientwriter({'op':'list'})
        if listed.get('ok'):return listed['clients']
    directory=os.environ.get('UI_REGISTRY_DIR','/inventory') if name=='registry' else '/inventory'
    return json.loads(Path(directory,name+'.json').read_text())[name if name=='clients' else 'models']

def private(req):
    return session(req)[1]

def signin():
    return RedirectResponse('/login',303)

endpoints={
    'groq':'https://api.groq.com/openai/v1/models',
    'mistral':'https://api.mistral.ai/v1/models',
    'openai':'https://api.openai.com/v1/models',
    'deepseek':'https://api.deepseek.com/models',
    'cerebras':'https://api.cerebras.ai/v1/models',
}

catalog_cache = {}
def public_catalog():
    if catalog_cache.get('until',0)>time.monotonic():
        return catalog_cache['data']
    catalog=fetch_catalog()
    catalog_cache.update(data=catalog,until=time.monotonic()+3600)
    return catalog

async def catalog_data():
    try:return await asyncio.to_thread(public_catalog)
    except (ValueError,OSError):return {}

OPENROUTER_CATALOG_URL = 'https://openrouter.ai/api/v1/models'
OPENROUTER_CATALOG_MAX_BYTES = 4 * 1024 * 1024
openrouter_catalog_lock = asyncio.Lock()
openrouter_catalog_cache = {}


def fetch_openrouter_catalog():
    request = urllib.request.Request(OPENROUTER_CATALOG_URL, headers={'Accept': 'application/json'})
    with urllib.request.build_opener(NoRedirect).open(request, timeout=8) as response:
        payload = response.read(OPENROUTER_CATALOG_MAX_BYTES + 1)
    if len(payload) > OPENROUTER_CATALOG_MAX_BYTES:
        raise ValueError('OpenRouter catalog exceeds the response limit')
    document = json.loads(payload)
    models = document.get('data') if isinstance(document, dict) else None
    if not isinstance(models, list) or not models or any(
        not isinstance(model, dict) or not isinstance(model.get('id'), str) or not model['id']
        for model in models
    ):
        raise ValueError('Invalid OpenRouter model list')
    return {model['id']: model for model in models}


async def openrouter_catalog():
    async with openrouter_catalog_lock:
        if openrouter_catalog_cache.get('until', 0) <= time.monotonic():
            try:
                models = await asyncio.to_thread(fetch_openrouter_catalog)
            except (OSError, ValueError):
                openrouter_catalog_cache.update(stale=True, until=time.monotonic() + 60)
            else:
                openrouter_catalog_cache.update(models=models, stale=False, until=time.monotonic() + 900)
        return openrouter_catalog_cache.get('models', {}), openrouter_catalog_cache['stale']


def openrouter_price(pricing, field):
    try:
        price = Decimal(str(pricing.get(field)))
        if price.is_finite() and 0 <= price <= 1_000_000:
            return f'{price * 1_000_000:.6f}'.rstrip('0').rstrip('.')
    except InvalidOperation:
        pass
    return '—'


async def openrouter_catalog_screen(q, controls):
    models, stale = await openrouter_catalog()
    if not models:
        return page('Provider catalog', nav() + controls + '<p>OpenRouter catalog unavailable.</p>', 503)
    inventory_rows = inventory('registry')
    registry = {row['model']: row for row in inventory_rows if row['provider'] == 'openrouter'}
    existing_names = {name for row in inventory_rows for name in (row['id'], row['model'])}
    rows = []
    for model_id, model in sorted(models.items()):
        name = model.get('name') or model_id
        if q.casefold() not in f'{model_id} {name}'.casefold():
            continue
        route = registry.get(model_id)
        status = ('Enabled' if route.get('enabled', True) else 'Disabled') if route else 'Catalog only'
        reason = ''
        if route is None:
            code = catalog_only_reason(model_id, model, existing_names)
            reason = CATALOG_ONLY_LABELS[code] if code else 'Eligible for disabled import'
        architecture = model.get('architecture')
        output = architecture.get('output_modalities') if isinstance(architecture, dict) else None
        modalities = ', '.join(value for value in output if isinstance(value, str)) if isinstance(output, list) else ''
        pricing = model.get('pricing')
        pricing = pricing if isinstance(pricing, dict) else {}
        params = model.get('supported_parameters')
        tools = ('Yes' if 'tools' in params else 'No') if isinstance(params, list) else '—'
        rows.append((model_id, name, route['id'] if route else '—', status, reason or '—', modalities or '—',
                     model.get('context_length') or '—', tools, openrouter_price(pricing, 'prompt'),
                     openrouter_price(pricing, 'completion')))
    freshness = 'Showing the last successful listing. Refresh failed.' if stale else ''
    summary = (f'<p>{len(models)} public listings from OpenRouter. Showing {len(rows)}. {freshness}</p>'
               '<p>Published base rates. Provider, tier, account access, and additional charges may vary.</p>')
    headers = ('Model ID', 'Name', 'Sovereign route', 'Registry', 'Eligibility', 'Output', 'Context', 'Tools',
               'Input $/1M', 'Output $/1M')
    return page('Provider catalog', nav() + controls + summary + table(headers, rows))


@app.get('/catalog')
async def catalog_screen(req:Request,provider:str='mistral',q:str=''):
    if not private(req):return signin()
    registry = inventory('registry')
    providers = sorted({'openrouter', *(row['provider'] for row in registry)})
    options = ''.join(f'<option {"selected" if name == provider else ""}>{escape(name)}</option>'
                      for name in providers)
    form = (f'<form><label>Provider <select name=provider>{options}</select></label>'
            f'<label>Search models<input name=q value="{escape(q)}"></label>'
            '<button>Show catalog</button></form>')
    if provider == 'openrouter':
        return await openrouter_catalog_screen(q, form)
    entries = (await catalog_data()).get(provider, {}).get('models', {})
    routes = {row['model'] for row in registry if row['provider'] == provider}
    rows=[(k,m.get('name',k),', '.join(m.get('modalities',{}).get('output',[])),m.get('status','—'),'Exact ID configured' if k in routes else 'No exact ID match') for k,m in sorted(entries.items()) if q.casefold() in f"{k} {m.get('name', '')}".casefold()]
    status=f'{len(rows)} public catalog entries' if entries else 'Public catalog unavailable for this provider'
    return page('Provider catalog',nav()+form+f'<p>{status}. Source: models.dev. Account access and aliases require provider verification.</p>'+table(['Model ID','Name','Output','Catalog status','Registry match'],rows))

@app.get('/providers')
async def providers(req:Request):
    row=private(req)
    if not row:return signin()
    models=inventory('registry')
    counts=Counter(m['provider'] for m in models)
    enabled=Counter(m['provider'] for m in models if m.get('enabled',True))
    catalog=await catalog_data()
    rows=[(k,len(catalog[k]["models"]) if k in catalog and "models" in catalog[k] else "Unknown",counts[k],enabled[k],', '.join(sorted({str(m.get('lane','')) for m in models if m['provider']==k}))) for k in sorted(counts)]
    options=''.join(f'<option>{k}</option>' for k in sorted(endpoints))
    probe=f"""<h2>Check a provider connection</h2><form class=filters method=post action="/providers/probe">
    <input type=hidden name=csrf value="{row[0]}"><label>Provider <select name=provider>{options}</select></label>
    <label>Provider API key<input required type=password name=key autocomplete=off></label>
    <p>The key is used once to list models. This check makes no inference request and saves no key.</p><button>Test and discover models</button></form>"""
    return page('Providers',nav('/providers')+'<p><a href=/providers/wizard>Add a provider and choose its models</a> | <a href=/providers/remove>Remove a provider</a> | <a href=/catalog>Browse public model catalogs</a> | <a href="/catalog?provider=openrouter">OpenRouter catalog</a></p>'+table(['Provider','Public catalog (models.dev)','Configured routes','Enabled routes','Lanes'],rows)+probe)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None

@app.post('/providers/probe')
async def probe(req:Request):
    row=private(req)
    if not row:return signin()
    f=await form(req)
    if not hmac.compare_digest(row[0],f.get('csrf','')):return PlainTextResponse('Invalid form',403)
    provider=f.get('provider','')
    key=f.get('key','').strip()
    if provider not in endpoints or not key or not key.isascii() or not key.isprintable():
        return page('Provider check',nav()+'<p>Select a supported provider and enter a valid key.</p>',400)
    def discover():
        request=urllib.request.Request(endpoints[provider],headers={'Authorization':'Bearer '+key,'Accept':'application/json','User-Agent':'SovereignRouter-Console/1.0'})
        with urllib.request.build_opener(NoRedirect).open(request,timeout=12) as resp:
            payload=resp.read(2000001)
        if len(payload)>2000000:raise ValueError()
        return sorted({m['id'] for m in json.loads(payload)['data'] if isinstance(m,dict) and isinstance(m.get('id'),str)})
    try:
        ids=await asyncio.to_thread(discover)
        configured={m.get('model') for m in inventory('registry') if m['provider']==provider}
        content=f'<p>{len(ids)} models returned. Registry unchanged.</p>'+table(['Model','Registry'],[(i,'Configured' if i in configured else 'Discovered') for i in ids])
    except HTTPError as e:
        content='<p>'+({401:'Provider rejected the key.',403:'Provider denied access.',429:'Provider rate or quota limit reached.'}.get(e.code,f'Provider returned HTTP {e.code}.'))+'</p>'
    except (ValueError,KeyError,TypeError,OSError):
        content='<p>Connection failed or the provider returned an unexpected model list.</p>'
    return page('Provider check',nav()+content)

@app.get('/models')
async def models(req:Request,q:str='',provider:str='',p:int=1):
    if not private(req):return signin()
    entries=inventory('registry')
    options='<option value="">All providers</option>'+''.join(f'<option {"selected" if k==provider else ""}>{escape(k)}</option>' for k in sorted({m['provider'] for m in entries}))
    controls=f'<form class=filters><label>Search models<input name=q value="{escape(q)}"></label><label>Provider <select name=provider>{options}</select></label><button>Filter</button></form>'
    rows=[(Markup(escape(m['id'])+badges(m)),m['provider'],m.get('lane',''), 'Enabled' if m.get('enabled',True) else 'Disabled',m.get('context_tokens','—'),m.get('input_usd_per_million','—'),m.get('output_usd_per_million','—'),m.get('price_confidence','—'),m.get('verified_until','—')) for m in entries if (not provider or provider==m['provider']) and q.casefold() in m['id'].casefold()]
    total=len(rows)
    rows,pager=paged(rows,p,{'q':q,'provider':provider})
    return page('Models',nav('/models')+controls+f'<p>{total} matching routes · <a href="/catalog?provider=openrouter">OpenRouter catalog</a></p>'+pager+table(['Model','Provider','Lane','Status','Context','Input $/1M','Output $/1M','Price confidence','Verified until'],rows)+pager)

def planned(title,current,spec,links):
    return page(title,nav('/'+links)+f'<p class=empty>Planned. {spec}</p><h2>What exists today</h2>{current}')

@app.get('/changes')
async def changes_screen(req:Request,kind:str='all',p:int=1):
    if not private(req):return signin()
    kind=kind if kind in auditlog.KINDS else 'all'
    total,_=auditlog.entries(db,kind,limit=0)
    pages=max(1,-(-total//PER_PAGE))
    p=min(max(p,1),pages)
    _,found=auditlog.entries(db,kind,PER_PAGE,(p-1)*PER_PAGE)
    rows=[(when(at),actor,action,target or '—',detail or '—','Done' if ok else 'Failed') for at,actor,action,target,detail,ok in found]
    names={'all':'Everything','clients':'Clients and keys given to them','keys':'Provider API keys','rules':'Rules and cost warnings','models':'Model approvals','security':'Sign-ins and password'}
    options=''.join(f'<option value="{k}"{" selected" if k==kind else ""}>{escape(v)}</option>' for k,v in names.items())
    filt=f'<form method=get class=filters><label>Show<select name=kind>{options}</select></label><button>Filter</button></form>'
    keep=f'&kind={kind}' if kind!='all' else ''
    prev=f'<a href="?p={p-1}{keep}">Previous</a>' if p>1 else ''
    nxt=f'<a href="?p={p+1}{keep}">Next</a>' if p<pages else ''
    pager=f'<div class=pager>{prev}<span>Page {p} of {pages}</span>{nxt}</div>' if pages>1 else ''
    intro=('<p>Every change made in this console, newest first: who, what and when. Failed attempts are listed too. '
           'No keys, passwords or admin keys are ever stored here, only names, fingerprints and short descriptions. '
           'Changes made on the router itself (outside the console) and before this log existed are not included; the revision lists below cover rules.</p>')
    log=f'<h2>Audit log</h2><p>{total} entries.</p>'+filt+table(['When','Who','Action','What','Detail','Result'],rows,'No changes recorded yet. The next change made here will appear in this list.')+pager
    try:revisions=[(f'Revision {i}',str(changed or 'before timestamps')) for i,changed in operator_policy.history()]
    except (OSError,ValueError,sqlite3.Error):revisions=None
    rev='<h2>Rule and cost-warning revisions</h2>'+(
        table(['Revision','Made (UTC)'],revisions,'No revisions yet.')+'<p>Preview and restore on <a href=/policy>Rules</a>.</p>' if revisions is not None
        else '<p class=empty>The policy store could not be read just now.</p>')
    return page('Changes',nav('/changes')+intro+log+rev)

@app.get('/backup')
async def backup_screen(req:Request):
    if not private(req):return signin()
    return planned('Backup','<ul><li>The model keeper keeps registry backups in its own data volume.</li><li>Console sign-in data lives in the console-data volume.</li></ul>','Export and import of state, config and checksums (GUI-SPEC section 9) are not built yet. Secrets will be excluded by default.','backup')

@app.get('/capabilities')
async def capabilities_screen(req:Request):
    if not private(req):return signin()
    return planned('Capabilities','<ul><li>Chat routing, tool-aware routing and task quality scores are live on <a href=/models>Models</a> and <a href=/pricing>Pricing</a>.</li></ul>','Routing by task and modality (OCR, speech, vision, embeddings, media jobs) is the backlog roadmap in Issue 40. Nothing here is enabled or authorised.','capabilities')

@app.get('/observability')
async def observability(req:Request):
    if not private(req):return signin()
    return page('Observability',nav('/observability')+'<p><a href="https://grafana.launchcollective.org/">Open Grafana dashboards</a></p>')

def merge_aliases(models):
    """One row per model: ids that name each other as aliases are the same model."""
    groups=[]
    for m in models:
        names={m['id'],*m.get('aliases',[])}
        joined=[g for g in groups if g['names']&names]
        merged={'names':names,'members':[m]}
        for g in joined:
            merged['names']|=g['names']
            merged['members']+=g['members']
            groups.remove(g)
        groups.append(merged)
    return groups

def review_candidates(provider,models,cards):
    found=[]
    for group in merge_aliases(models):
        if any(m['configured'] for m in group['members']):continue
        ids=sorted((m['id'] for m in group['members']),key=lambda i:(i.endswith('latest'),len(i),i))
        card=next((cards[n] for n in ids+sorted(group['names']) if n in cards),{})
        first=group['members'][0]
        cost=card.get('cost',{})
        found.append({'id':ids[0],'also':sorted(group['names']-{ids[0]}),
            'kind':model_kind(ids[0],next((m['capabilities'] for m in group['members'] if m.get('capabilities')),{}),card),
            'input':cost.get('input'),'output':cost.get('output'),
            'context':card.get('limit',{}).get('context'),'evidence':first['evidence']})
    # Priced before unpriced, then cheapest first.
    found.sort(key=lambda c:(c['input'] is None or c['output'] is None,(c['input'] or 0)+(c['output'] or 0),c['id']))
    return found

@app.get('/review')
async def review_screen(req:Request,provider:str='mistral',kind:str='chat'):
    if not private(req):return signin()
    try:report=json.loads(Path('/discovery/review.json').read_text())
    except (ValueError,OSError):return page('Route review',nav('/review')+'<p>Discovery results are pending.</p>')
    providers=report['providers']
    data=next((x for x in providers if x['provider']==provider),None)
    options=''.join(f'<option {"selected" if x["provider"]==provider else ""}>{escape(x["provider"])}</option>' for x in providers)
    kinds=''.join(f'<option {"selected" if k==kind else ""}>{k}</option>' for k in (*KINDS,'all'))
    form=f'<form><label>Provider <select name=provider>{options}</select></label><label>Type <select name=kind>{kinds}</select></label><button>Show candidates</button></form>'
    if data is None:return page('Route review',nav('/review')+form,404)
    cards=(await catalog_data()).get(CATALOG_NAMES.get(provider,provider),{}).get('models',{})
    candidates=review_candidates(provider,data['models'],cards)
    shown=[c for c in candidates if kind in ('all',c['kind'])]
    counts=Counter(c['kind'] for c in candidates)
    totals=', '.join(f'{counts[k]} {k}' for k in KINDS if counts[k]) or 'none'
    dash=lambda value:'—' if value is None else value
    rows=[(c['id'],', '.join(c['also']) or '—',c['kind'],dash(c['input']),dash(c['output']),dash(c['context']),c['evidence']) for c in shown]
    checked=time.strftime('%Y-%m-%d %H:%M',time.localtime(report['checked'])) if report.get('checked') else 'unknown'
    content=f"<p>{escape(data['status'])}, checked {checked}. Models this provider offers that the router does not use yet. Nothing here is switched on or has been tested.</p><p>Not yet configured: {totals}. Showing {len(rows)}.</p>"
    note='<p><small>Prices and context come from the public models.dev catalog and are blank when it has no matching entry. Type is a best guess.</small></p>'
    return page('Route review',nav('/review')+form+content+table(['Model ID','Other names','Type','Input $/1M','Output $/1M','Context','Evidence'],rows)+note)

# ---------------------------------------------------------------- settings
KEY_SOCKET=os.environ.get('KEY_SOCKET','/run/keywriter/keys.sock')

def keywriter(message):
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(20)
            client.connect(KEY_SOCKET)
            client.sendall(json.dumps(message).encode()+b'\n')
            with client.makefile('rb') as reply:
                return json.loads(reply.readline(100_000))
    except (OSError,ValueError):
        return {'ok':False,'error':'writer_unavailable'}

def confirm_password(password):
    """True, False, or None when too many wrong attempts."""
    now=int(time.time())
    db.execute("DELETE FROM confirm_failures WHERE at<?",(now-300,))
    if db.execute("SELECT count(*) FROM confirm_failures").fetchone()[0]>=5:
        return None
    salt,expected=db.execute("SELECT salt,digest FROM account").fetchone()
    if hmac.compare_digest(digest(password,salt),expected):
        return True
    db.execute("INSERT INTO confirm_failures VALUES(?)",(now,))
    return False

async def signed_form(req):
    """(session id, csrf, fields) for a valid signed-in POST, else a response."""
    key,row=session(req)
    if not row:
        return signin()
    fields=await form(req)
    if not hmac.compare_digest(row[0].encode(),fields.get('csrf','').encode()):
        return PlainTextResponse('Invalid form',403)
    return key,row[0],fields

def password_problem(result,back):
    if result:
        return None
    text='Too many wrong passwords. Try again in five minutes.' if result is None else 'That console password is not right. Nothing changed.'
    return page('Not saved',nav()+f'<p>{text}</p><p><a href="{back}">Back</a></p>',429 if result is None else 401)

def hidden(csrf):
    return f'<input type=hidden name=csrf value="{csrf}">'

ADMIN_FIELD='<input type=password name=admin_key autocomplete=new-password>'
PASSWORD_FIELD='<label>Your console password<input type=password name=password autocomplete=current-password required></label>'

PROBLEMS={
    'invalid_key':'That does not look like an API key (8 or more characters, no spaces).',
    'unknown_provider':'Unknown provider.',
    'nothing_to_undo':'There is no earlier key for that provider.',
    'writer_unavailable':'The key service is not running.',
    'storage_error':'The key file could not be written.',
    'invalid_admin_key':'That does not look like the router admin key.',
    'admin_key_rejected':'The router rejected that admin key.',
    'router_unreachable':'The router could not be reached.',
    'router_error':'The router returned an error while reloading.',
    'invalid_provider_name':'Provider names are 3 to 32 lowercase letters, digits or hyphens, starting with a letter, and cannot be a built-in name.',
    'invalid_base_url':'The base URL must be https on port 443 and point to a public host (no credentials, query or private address).',
    'provider_exists':'A custom provider with that name already uses a different base URL.',
}

def problem(result):
    return PROBLEMS.get(result.get('error'),'The request failed.')

async def apply_now(admin_key):
    result=await asyncio.to_thread(keywriter,{'op':'reload','admin_key':admin_key})
    if result.get('ok'):
        return 'The router reloaded and is using the saved keys.'
    return problem(result)+' The saved key takes effect at the next router reload or restart.'

@app.get('/settings')
async def settings_screen(req:Request):
    if not private(req):return signin()
    return page('Settings',nav('/settings')+'<h2><a href=/settings/keys>API keys</a></h2><p>Add or replace the keys for inference providers.</p><h2><a href=/settings/password>Console password</a></h2><p>Change the password for this console.</p><h2><a href=/settings/two-step>Two-step sign-in</a></h2><p>Ask for an authenticator code as well as the password.</p><h2><a href=/settings/viewer>Read-only viewer</a></h2><p>Let a second person look at everything and change nothing.</p>')

@app.get('/settings/keys')
async def keys_screen(req:Request):
    row=private(req)
    if not row:return signin()
    csrf=row[0]
    result=await asyncio.to_thread(keywriter,{'op':'list'})
    if not result.get('ok'):
        return page('API keys',nav()+f'<p>{problem(result)}</p>',503)
    try:routes=Counter(m['provider'] for m in inventory('registry') if m.get('enabled',True))
    except (OSError,ValueError,KeyError):routes={}
    rows=[]
    for k in result['keys']:
        state='Unreadable' if k.get('unreadable') else 'Saved' if k['saved'] else 'No key'
        changed=time.strftime('%Y-%m-%d %H:%M',time.localtime(k['modified'])) if k.get('modified') else '—'
        rows.append((k['provider'],state,k.get('length','—'),k.get('fingerprint','—'),changed,routes.get(k['provider'],0)))
    options=''.join(f'<option>{escape(k["provider"])}</option>' for k in result['keys'])
    save=f"""<h2>Add or replace a key</h2><form method=post action=/settings/keys/save>{hidden(csrf)}
    <label>Provider <select name=provider required><option value="">Choose a provider</option>{options}</select></label>
    <label>API key<input type=password name=key autocomplete=new-password required></label>
    <label>Router admin key (optional, applies the change right away){ADMIN_FIELD}</label>
    <button>Save key</button></form>"""
    undoable=''.join(f'<option>{escape(k["provider"])}</option>' for k in result['keys'] if k['can_undo'])
    undo=f"""<h2>Put back the previous key</h2><form method=post action=/settings/keys/undo>{hidden(csrf)}
    <label>Provider <select name=provider>{undoable}</select></label><button>Restore previous key</button></form>""" if undoable else ''
    apply=f"""<h2>Apply saved keys</h2><form method=post action=/settings/keys/reload>{hidden(csrf)}
    <label>Router admin key<input type=password name=admin_key autocomplete=new-password required></label><button>Reload router</button></form>
    <p>Reload also re-reads the model registry and client list.</p>"""
    note='<p>Saved keys are never shown. The fingerprint changes when the key changes. <a href=/providers>Test a key</a> before saving it.</p>'
    return page('API keys',nav()+note+table(['Provider','Key','Length','Fingerprint','Last changed','Enabled routes'],rows)+save+undo+apply)

async def change_key(req,operation):
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed
    fields=signed[2]
    provider=fields.get('provider','')
    message={'op':operation,'provider':provider}
    if operation=='save':message['key']=fields.get('key','').strip()
    result=await asyncio.to_thread(keywriter,message)
    back='<p><a href=/settings/keys>Back to API keys</a></p>'
    label=f'key.{operation}'
    if not result.get('ok'):
        auditlog.record(db,label,provider,problem(result),ok=False)
        return page('Not saved',nav()+f'<p>{problem(result)}</p>'+back,400)
    if result.get('unchanged'):
        text=f'{escape(provider)} already has that key. Nothing changed.'
    else:
        verb='Saved the new key for' if operation=='save' else 'Restored the previous key for'
        text=f'{verb} {escape(provider)} (fingerprint {escape(result["key"].get("fingerprint","—"))}).'
    admin=fields.get('admin_key','').strip()
    applied=await apply_now(admin) if admin else 'It takes effect at the next router reload or restart.'
    # Provider name and fingerprint only: never the key itself.
    auditlog.record(db,label,provider,('No change (same key). ' if result.get('unchanged') else '')+f'Fingerprint {result["key"].get("fingerprint","—")}. '+('Router reloaded.' if applied.startswith('The router reloaded') else 'Not yet applied to the router.'))
    return page('API keys',nav()+f'<p>{text}</p><p>{applied}</p>'+back)

@app.post('/settings/keys/save')
async def save_key(req:Request):
    return await change_key(req,'save')

@app.post('/settings/keys/undo')
async def undo_key(req:Request):
    return await change_key(req,'undo')

@app.post('/settings/keys/reload')
async def reload_keys(req:Request):
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed
    text=await apply_now(signed[2].get('admin_key','').strip())
    done=text.startswith('The router reloaded')
    auditlog.record(db,'key.reload','router','Router reloaded.' if done else 'Reload did not complete.',ok=done)
    return page('API keys',nav()+f'<p>{text}</p><p><a href=/settings/keys>Back to API keys</a></p>')

@app.get('/settings/password')
async def password_screen(req:Request):
    row=private(req)
    if not row:return signin()
    return page('Console password',nav()+f"""<form method=post action=/settings/password>{hidden(row[0])}
    <label>Current password<input type=password name=password autocomplete=current-password required></label>
    <label>New password (12 characters or more)<input type=password name=new autocomplete=new-password minlength=12 required></label>
    <label>New password again<input type=password name=again autocomplete=new-password minlength=12 required></label>
    <button>Change password</button></form>""")

@app.post('/settings/password')
async def change_password(req:Request):
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed
    session_id,_,fields=signed
    failed=password_problem(confirm_password(fields.get('password','')),'/settings/password')
    if failed:return failed
    new=fields.get('new','')
    if len(new)<12 or new!=fields.get('again',''):
        return page('Not changed',nav()+'<p>The new password must be 12 characters or more and typed the same twice.</p><p><a href=/settings/password>Back</a></p>',400)
    salt=os.urandom(16)
    db.execute("UPDATE account SET salt=?,digest=? WHERE id=1",(salt,digest(new,salt)))
    db.execute("DELETE FROM sessions WHERE id<>?",(session_id,))
    (data/'initial-password').unlink(missing_ok=True)
    auditlog.record(db,'auth.password_change','console','Console password changed; other sessions signed out.')
    return page('Console password',nav()+'<p>Password changed. Other sessions were signed out.</p>')

# ---------------------------------------------------------------- pricing
CATEGORIES=('code','reasoning','chat','infra','long-context','tooling')

def request_cost(m,input_tokens,output_tokens,cached_tokens):
    """Same arithmetic as ModelEntry.estimate_cost in src/registry.py."""
    cached=min(cached_tokens,input_tokens)
    cached_rate=m.get('cached_input_usd_per_million')
    if cached_rate is None:cached_rate=m['input_usd_per_million']
    return ((input_tokens-cached)*m['input_usd_per_million']+cached*cached_rate+output_tokens*m['output_usd_per_million'])/1_000_000

def money(value):
    if value==0:return '$0'
    if value>=1:return f'${value:,.2f}'
    return f'${value:.4f}' if value>=0.01 else f'${value:.6f}'

@app.get('/pricing')
async def pricing(req:Request,category:str='code',minimum:int=3,input_tokens:int=4000,output_tokens:int=1000,cached_tokens:int=0,requests:int=1000,p:int=1):
    if not private(req):return signin()
    if category not in CATEGORIES:category='code'
    minimum=min(max(minimum,1),5)
    input_tokens,output_tokens,cached_tokens=(min(max(v,0),10_000_000) for v in (input_tokens,output_tokens,cached_tokens))
    requests=min(max(requests,1),100_000_000)
    today=time.strftime('%Y-%m-%d')
    found=[]
    for m in inventory('registry'):
        score=m.get('quality',{}).get(category)
        until=m.get('verified_until')
        if not m.get('enabled',True) or (until and until<today) or score is None or score<minimum:continue
        if m.get('context_tokens',0)<input_tokens+output_tokens:continue
        if m.get('input_usd_per_million') is None or m.get('output_usd_per_million') is None:continue
        found.append((request_cost(m,input_tokens,output_tokens,cached_tokens),-score,m['id'],m))
    found.sort(key=lambda row:row[:3])
    rows=[(name,m.get('lane',''),-score,money(cost),money(cost*requests),m.get('price_confidence','—'),m.get('price_verified_at','—'),m.get('verified_until','—')) for cost,score,name,m in found]
    options=''.join(f'<option {"selected" if c==category else ""}>{c}</option>' for c in CATEGORIES)
    inputs=''.join(f'<label>{label}<input type=number min={low} name={name} value={value}></label>' for label,name,value,low in [('Minimum score (1 to 5)','minimum',minimum,1),('Input tokens per request','input_tokens',input_tokens,0),('Output tokens per request','output_tokens',output_tokens,0),('Cached input tokens per request','cached_tokens',cached_tokens,0),('Number of requests','requests',requests,1)])
    if found:
        free=next((r for r in found if r[0]==0),None)
        paid=next((r for r in found if r[0]>0),None)
        picks=[]
        if free:picks.append(f'<div><span>Best free</span><b>{escape(free[2])}</b><span>Score {-free[1]}</span></div>')
        if paid:picks.append(f'<div><span>Cheapest paid</span><b>{escape(paid[2])}</b><span>{money(paid[0]*requests)} for {requests:,} requests, score {-paid[1]}</span></div>')
        summary='<div class=cards>'+''.join(picks)+'</div>'
    else:
        summary='<p class=empty>No enabled route meets those settings.</p>'
    total=len(rows)
    rows,pager=paged(rows,p,{'category':category,'minimum':minimum,'input_tokens':input_tokens,'output_tokens':output_tokens,'cached_tokens':cached_tokens,'requests':requests})
    caveat='<p><small>Token prices only, from the registry. Free routes also have provider rate limits. Only tooling and long-context scores have tests behind them so far.</small></p>'
    return page('Pricing',nav('/pricing')+f'<form class=filters><label>Task type <select name=category>{options}</select></label>{inputs}<button>Calculate</button></form>'+summary+caveat+f'<p>{total} matching routes</p>'+pager+table(['Route','Lane','Score','Per request',f'{requests:,} requests','Price confidence','Price checked','Valid until'],rows)+pager)

# ---------------------------------------------------------------- new models
# The keeper (keeper.py) does the scanning, testing and registry writes. The
# console shows what it did and records which paid models were approved.
KEEPER_DATA=Path(os.environ.get('KEEPER_DATA','/keeper'))
APPROVALS=Path(os.environ.get('KEEPER_APPROVALS','/requests/approvals.json'))
QUEUE_PAGE=25

def keeper_file(path,default):
    try:return json.loads(Path(path).read_text())
    except (OSError,ValueError):return default

def run_summary(title,report):
    if not report:return f'<h2>{title}</h2><p>No run yet.</p>'
    when=time.strftime('%Y-%m-%d %H:%M',time.localtime(report['started']))
    state='finished' if report.get('finished') else 'still running'
    outcomes=(('added','Switched on'),('renewed','Re-tested, renewed'),('not_renewed','Re-test inconclusive'),
              ('rejected','Failed the tests'),('inconclusive','Too few answers'),('unreachable','Did not answer'),
              ('deferred','Waiting'),('skipped','Skipped'),('removed','Provider switched off'),('errors','Error'))
    rows=[(r['id'],label,r.get('tooling','—'),r.get('chat','—'),r.get('code','—'),r.get('reasoning','—'),
           r.get('why') or r.get('unreachable') or r.get('error') or (f"{r['routes_switched_off']} routes switched off" if 'routes_switched_off' in r else ''))
          for name,label in outcomes for r in report.get(name,[])]
    counts=', '.join(f'{len(report.get(name,[]))} {label.lower()}' for name,label in outcomes if report.get(name)) or 'nothing to do yet'
    return (f'<h2>{title}</h2><p>Started {when}, {state}: {escape(counts)}. Paid test spend about ${report.get("spent",0):.2f}.</p>'
            +(table(['Model','Result','Tools','Chat','Code','Reasoning','Note'],rows) if rows else ''))

@app.get('/approvals')
async def approvals_screen(req:Request,q:str=''):
    row=private(req)
    if not row:return signin()
    queue=keeper_file(KEEPER_DATA/'queue.json',[])
    asked={a['key'] for a in keeper_file(APPROVALS,[])}
    shown=[c for c in queue if q.casefold() in c['key'].casefold() and c['key'] not in asked]
    boxes=''.join(f'<tr><td><input type=checkbox name=m{i} value="{escape(c["key"])}" aria-label="Approve {escape(c["model"])}"></td>'
        f'<td>{escape(c["provider"])}</td><td>{escape(c["model"])}</td><td>{money(c["input"])}</td><td>{money(c["output"])}</td>'
        f'<td>{escape(c.get("context") or "—")}</td><td>{money(c["test_usd"])}</td></tr>' for i,c in enumerate(shown[:QUEUE_PAGE]))
    search=f'<form><label>Search paid models<input name=q value="{escape(q)}"></label><button>Search</button></form>'
    if boxes:
        choose=(f'<form method=post action=/approvals>{hidden(row[0])}<div class=scroll><table><thead><tr><th>Approve</th><th>Provider</th><th>Model</th>'
            f'<th>Input $/1M</th><th>Output $/1M</th><th>Context</th><th>Test cost, about</th></tr></thead><tbody>{boxes}</tbody></table></div>'
            f'<button>Test and add the ticked models</button></form>')
    else:
        choose='<p>No paid models are waiting.</p>'
    intro=('<p>Free models are tested and switched on automatically, for public requests only. Paid models wait here. '
           'An approved model is tested (that costs money) and switched on if it passes. It serves ordinary requests, '
           'but not sensitive ones.</p>')
    paid=(f'<h2>Paid models</h2><p>{len(shown)} waiting, cheapest first, showing {min(len(shown),QUEUE_PAGE)}. '
          f'{len(asked)} approved so far.</p>')
    return page('New models',nav('/approvals')+intro+run_summary('Last daily run',keeper_file(KEEPER_DATA/'last-run.json',None))
        +run_summary('Last approved batch',keeper_file(KEEPER_DATA/'last-approved.json',None))+paid+search+choose)

@app.post('/approvals')
async def approve_models(req:Request):
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed
    fields=signed[2]
    known={c['key'] for c in keeper_file(KEEPER_DATA/'queue.json',[])}
    chosen=[v for k,v in fields.items() if k.startswith('m') and v in known][:QUEUE_PAGE]
    back='<p><a href=/approvals>Back to new models</a></p>'
    if not chosen:return page('Nothing approved',nav()+'<p>Tick at least one model.</p>'+back,400)
    audit = {
        'at': int(time.time()),
        'approval_id': secrets.token_hex(16),
        'account': CONSOLE_ACCOUNT,
        'source': 'operator_console',
    }
    kept = [a for a in keeper_file(APPROVALS, []) if a['key'] not in chosen]
    temporary = APPROVALS.with_suffix('.tmp')
    temporary.write_text(json.dumps(kept + [{'key': key, **audit} for key in chosen]))
    temporary.chmod(0o644)  # the keeper runs as another user and only reads
    os.replace(temporary, APPROVALS)
    auditlog.record(db,'models.approve',f'{len(chosen)} paid models',', '.join(chosen[:10])+(' and more' if len(chosen)>10 else ''))

    logging.getLogger("uvicorn.error").info(
        "paid_model_approval %s", json.dumps({**audit, 'keys': chosen})
    )
    return page('Approved', nav() +
                f'<p>{len(chosen)} approved. Testing starts within a minute.</p>'
                f'<p>Approval reference <code>{audit["approval_id"]}</code></p>' + back)


# The policy volume contains owner policy only. Client credentials stay in inventory.
import operator_policy
from decimal import Decimal, InvalidOperation


LOCKED = """<h2>Locked constraints</h2><ul class=locked>
<li>Sensitive traffic only reaches providers cleared for it. No rule or pin changes that.</li>
<li>A pin never serves a disabled model, and never carries sensitive traffic to an uncleared provider (that request is refused, not rerouted).</li>
<li>Daily amounts here are warnings. The router never refuses a request for budget reasons.</li></ul>"""

def policy_options(values):
    return ''.join(f'<option>{escape(value)}</option>' for value in values)


@app.get('/policy')
def policy_screen(req: Request):
    row = private(req)
    if not row:
        return signin()
    version, active = operator_policy.current()
    clients = policy_options(c['id'] for c in inventory('clients'))
    models = policy_options(sorted(m['id'] for m in inventory('registry') if m.get('enabled', True)))
    token = hidden(row[0]) + f'<input type=hidden name=base value="{version}">'
    client_field = f'<label>Client<select name=client>{clients}</select></label>'
    common = f'<form method=post class=filters action=/policy/preview>{token}'
    rules = table(['Priority', 'Client', 'Task', 'Preferred eligible model'],
                  [(i, r['client'], r['task'], r['model']) for i,r in enumerate(active['rules'],1)],
                  empty='No routing rules yet. Routing follows the default cost and quality order.')
    warnings = table(['Client', 'Daily warning (USD)'], sorted(active['warnings'].items()),
                     empty='No cost warnings set yet. Warnings alert you; they never block a request.')
    content = f"""<p>Active revision {version} <small>(each saved change creates a new revision you can restore)</small></p><h2>Cost warnings</h2>{warnings}
{common}<input type=hidden name=action value=warning>{client_field}
<label>Daily spend warning in USD (alert only)<input name=amount type=number min=0.01 step=0.01 required></label>
<button>Preview warning</button></form><h2>Routing rules</h2>{rules}
<p>New rules take first priority. Preferences apply to eligible models within the selected lane and quality floor. Explicit pins and sticky sessions retain precedence.</p>
{common}<input type=hidden name=action value=rule>{client_field}
<label>Task<select name=task>{policy_options(operator_policy.TASKS)}</select></label>
<label>Preferred model<select name=model>{models}</select></label>
<button>Preview rule</button></form>"""
    if version:
        content += f"""{common}<input type=hidden name=action value=rollback>
<label>Restore revision<input type=number min=0 max={version-1} name=restore required></label>
<button>Preview rollback</button></form>"""
    return page('Rules', nav('/policy') + LOCKED + content)


def proposed_policy(fields):
    base, policy = operator_policy.current()
    if int(fields['base']) != base:
        raise ValueError('The active revision changed. Reload Policy.')
    action = fields['action']
    if action == 'rollback':
        revision = int(fields['restore'])
        if not 0 <= revision < base:
            raise ValueError('Choose an earlier revision.')
        return base, policy, revision, f'Restore all warnings and rules from revision {revision}.'
    client = fields['client']
    if client not in {c['id'] for c in inventory('clients')}:
        raise ValueError('Unknown client.')
    if action == 'warning':
        amount = Decimal(fields['amount'])
        if not amount.is_finite() or not Decimal('0.01') <= amount <= Decimal('1000000000') or amount != amount.quantize(Decimal('0.01')):
            raise ValueError('Enter a positive USD amount with at most two decimal places.')
        policy['warnings'][client] = float(amount)
        return base, policy, None, f'Warn when {client} reaches USD {amount:.2f} in a gateway accounting day. Traffic continues.'
    if action != 'rule':
        raise ValueError('Unknown change.')
    task, model = fields['task'], fields['model']
    if task not in operator_policy.TASKS or model not in {m['id'] for m in inventory('registry') if m.get('enabled', True)}:
        raise ValueError('Choose an available task and enabled model.')
    policy['rules'] = [dict(client=client, task=task, model=model)] + [
        r for r in policy['rules'] if (r['client'], r['task']) != (client, task)]
    return base, policy, None, f'Prefer {model} for {client} when task matches {task}.'


@app.post('/policy/{operation}')
async def policy_change(req: Request, operation: str):
    signed = await signed_form(req)
    if not isinstance(signed, tuple):
        return signed
    _, csrf, fields = signed
    try:
        base, policy, restore, summary = proposed_policy(fields)
        if operation == 'apply':
            operator_policy.commit(base, policy, restore)
            auditlog.record(db, 'policy.rollback' if restore is not None else f'policy.{fields["action"]}',
                            f'revision {base+1}', summary)
            return RedirectResponse('/policy',303)
        if operation not in ('preview','test'):
            raise ValueError('Unknown action.')
        carry = hidden(csrf) + ''.join(
            f'<input type=hidden name="{k}" value="{escape(fields[k])}">'
            for k in ('base','action','client','task','model','amount','restore') if k in fields)
        content = f'<p>{escape(summary)}</p>'
        if fields['action'] == 'rule':
            if operation == 'test':
                payload = dict(model='auto', messages=[dict(role='user', content=fields['sample'])],
                               operator_rule_preview=dict(model=fields['model'],task=fields['task']))
                request = urllib.request.Request(os.environ.get('POLICY_SHADOW_URL','http://192.168.0.166:6075/v1/shadow'),
                    data=json.dumps(payload).encode(), headers={'Content-Type':'application/json','Authorization':'Bearer '+fields['client_key']})
                with await asyncio.to_thread(urllib.request.urlopen, request, timeout=12) as response:
                    trace = json.loads(response.read(2_000_000))
                if trace.get('client') != fields['client'] or trace.get('operator_policy_preview') is not True:
                    raise ValueError('Check the client key and gateway policy-preview version.')
                content += '<h2>Shadow decision</h2>'+table(['Task','Chosen model','Data class'],[
                    (trace['task_class'], (trace.get('would_route_to') or {}).get('model','No eligible route'), trace['data_class'])])
                content += table(['Skipped model','Reason'],[(x['model'],x['reason']) for x in trace['skipped']])
            content += f'<form method=post action=/policy/test>{carry}<label>Sample request<input name=sample required></label><label>Client API key<input type=password name=client_key required autocomplete=off></label><button>Test route without inference</button></form>'
        content += f'<form method=post action=/policy/apply>{carry}<button>Apply revision</button></form>'
        return page('Preview policy change', nav('/policy') + content)
    except (KeyError, ValueError, InvalidOperation, OSError, sqlite3.Error) as exc:
        detail = str(exc) if type(exc) is ValueError else 'Check the submitted fields, policy volume and gateway availability.'
        return page('Policy change failed', nav('/policy') + f'<p>{escape(detail)}</p>', 400)


# ---------------------------------------------------------------- clients
CLIENT_SOCKET=os.environ.get('CLIENT_SOCKET','/run/clientwriter/clients.sock')
ROUTER_URL=os.environ.get('ROUTER_PUBLIC_URL','http://192.168.0.166:6075/v1').rstrip('/')
LANE_CHOICES=('private-free','public-only-free','paid','premium')
LANE_HELP={'private-free':'no-training providers','public-only-free':'free tiers, never sensitive data','paid':'pay-as-you-go','premium':'strongest models'}
CLIENT_PROBLEMS={
    'invalid_id':'Client id: 2 to 32 characters, lower-case letters, digits, - or _, starting with a letter or digit.',
    'id_taken':'A client with that id already exists.',
    'invalid_lanes':'Choose at least one lane.',
    'invalid_daily_target':'Daily target must be a number from 0 to 10000.',
    'invalid_providers':'Unknown provider in the sensitive-cleared list.',
    'invalid_overlap':'Overlap must be 0 to 10080 minutes.',
    'unknown_client':'No such client.',
    'confirmation_mismatch':'Type the client id exactly to confirm deletion.',
    'admin_key_needed':'Enter the router admin key.',
    'admin_key_rejected':'The router rejected the admin key.',
    'router_unreachable':'The router could not be reached.',
    'writer_unavailable':'The client service is not running.',
    'storage_error':'The client file could not be written.',
}

def clientwriter(message):
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(25)
            client.connect(CLIENT_SOCKET)
            client.sendall(json.dumps(message).encode()+b'\n')
            with client.makefile('rb') as reply:
                return json.loads(reply.readline(500_000))
    except (OSError,ValueError):
        return {'ok':False,'error':'writer_unavailable'}

def client_problem(code,status=400,back='/clients'):
    text=CLIENT_PROBLEMS.get(code,'The change was not made.')
    return page('Clients',nav('/clients')+f'<p>{escape(text)}</p><p><a href="{back}">Back</a></p>',status)

def when(ts):
    return time.strftime('%Y-%m-%d %H:%M',time.localtime(ts)) if ts else 'Never'

def reload_note(reload):
    if reload.get('applied'):return 'The router has reloaded and the change is live.'
    reason=reload.get('reason')
    if reason=='admin_key_needed':return 'Saved. It takes effect when the router reloads (API keys page, Apply saved keys).'
    return 'Saved, but the router did not reload: '+CLIENT_PROBLEMS.get(reason,'try Apply saved keys.')

def lane_boxes(selected=()):
    return ''.join(f'<label><input type=checkbox name="lane_{l}" value=1 {"checked" if l in selected else ""}> {l} <small>({LANE_HELP[l]})</small></label>' for l in LANE_CHOICES)

def policy_fields(fields):
    return {'lanes':[l for l in LANE_CHOICES if fields.get('lane_'+l)],
            'premium_allowed':bool(fields.get('premium_allowed')),
            'daily_target_usd':fields.get('daily_target_usd','').strip(),
            'sensitive_cleared_providers':[p for p in re.split(r'[\s,]+',fields.get('cleared','').strip()) if p]}

def snippets(client_id,key):
    base=ROUTER_URL
    blocks=[
     ('Settings to paste (any OpenAI-compatible client)',f'Base URL: {base}\nAPI key:  {key}\nModel:    auto'),
     ('Environment variables',f'OPENAI_BASE_URL={base}\nOPENAI_API_KEY={key}'),
     ('curl',f"curl {base}/chat/completions \\\n  -H 'Authorization: Bearer {key}' \\\n  -H 'Content-Type: application/json' \\\n  -d '{{\"model\":\"auto\",\"messages\":[{{\"role\":\"user\",\"content\":\"Say hello\"}}]}}'"),
     ('Python (openai SDK)',f'from openai import OpenAI\nclient = OpenAI(base_url="{base}", api_key="{key}")\nprint(client.chat.completions.create(model="auto", messages=[{{"role": "user", "content": "Say hello"}}]))'),
     ('n8n, OpenClaw, Hermes, TwentyCRM',f'Use each tool\'s OpenAI-compatible provider setting:\n  Base URL: {base}\n  API key:  {key}\n  Model:    auto  (or cheap, strong, premium, code, long)'),
    ]
    return ''.join(f'<h3>{escape(t)}</h3><textarea readonly rows={min(9,body.count(chr(10))+2)} cols=80 style="width:100%;font-family:monospace;background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:.4rem;padding:.6rem">{escape(body)}</textarea>' for t,body in blocks)

def key_page(title,client_id,key,reload):
    warning='<p><strong>Copy this key now. It is shown once and cannot be recovered; the router keeps only a hash.</strong> Click in a box and press Ctrl+A, then Ctrl+C. If you lose it, rotate the key.</p>'
    return page(title,nav('/clients')+warning+f'<h2>Key for {escape(client_id)}</h2>'+snippets(client_id,key)+f'<p>{escape(reload_note(reload))}</p><p><a href="/clients/{escape(client_id)}">Open client</a></p>')

@app.get('/clients')
async def clients_screen(req:Request):
    if not private(req):return signin()
    result=await asyncio.to_thread(clientwriter,{'op':'list'})
    if not result.get('ok'):
        # Fall back to the read-only inventory so the page still works.
        rows=[(c['id'],', '.join(c.get('lanes',[])),c.get('daily_target_usd','—'),'Yes' if c.get('premium_allowed') else 'No','—','—') for c in inventory('clients')]
        return page('Clients',nav('/clients')+'<p>The client service is not running, so clients are read-only.</p>'+table(['Client','Lanes','Daily target USD (alert only)','Premium','Status','Key'],rows))
    rows=''.join(f'<tr><td><a href="/clients/{escape(c["id"])}">{escape(c["id"])}</a></td><td>{escape(", ".join(c["lanes"]))}</td><td>{escape(c["daily_target_usd"])}</td><td>{"Yes" if c["premium_allowed"] else "No"}</td><td>{"Disabled" if c["disabled"] else "Active"}</td><td>{escape(c["fingerprint"])}</td></tr>' for c in result['clients'])
    grid='<div class=scroll><table><thead><tr><th>Client</th><th>Lanes</th><th>Daily target USD (alert only)</th><th>Premium</th><th>Status</th><th>Key fingerprint</th></tr></thead><tbody>'+rows+'</tbody></table></div>'
    return page('Clients',nav('/clients')+'<p><a href=/clients/new>Add a client</a> · <a href=/policy>Manage cost warnings and routing rules</a></p><p>Daily targets and cost warnings are USD per day and only raise alerts. Neither blocks a request.</p>'+grid)

@app.get('/clients/new')
async def client_new(req:Request):
    row=private(req)
    if not row:return signin()
    providers=', '.join(keywriter_providers())
    form_html=f"""<form method=post action=/clients/create>{hidden(row[0])}
    <label>Client id<input name=id required pattern="[a-z0-9][a-z0-9_-]{{1,31}}" autocomplete=off></label>
    <fieldset><legend>Lanes</legend>{lane_boxes(('private-free','paid'))}</fieldset>
    <label><input type=checkbox name=premium_allowed value=1> Premium allowed</label>
    <label>Daily target USD (steers and alerts, never blocks)<input name=daily_target_usd value=1.00 inputmode=decimal required></label>
    <label>Providers cleared for this client's sensitive prompts (default none)<input name=cleared autocomplete=off placeholder="none"></label>
    <p><small>Known providers: {escape(providers)}</small></p>
    <label>Router admin key (optional, makes the client live right away){ADMIN_FIELD}</label>
    <button>Create client and show key</button></form>"""
    return page('Add a client',nav('/clients')+form_html)

def keywriter_providers():
    import keywriter as kw
    return kw.PROVIDERS  # built in only: custom providers can never be sensitive-cleared from here

@app.post('/clients/create')
async def client_create(req:Request):
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed
    f=signed[2]
    fields=policy_fields(f)
    reply=await asyncio.to_thread(clientwriter,{'op':'create','id':f.get('id','').strip(),**fields,'admin_key':f.get('admin_key','').strip()})
    note=f'Lanes {", ".join(fields["lanes"]) or "none"}; premium {"yes" if fields["premium_allowed"] else "no"}; daily target USD {fields["daily_target_usd"]}'
    if not reply.get('ok'):
        auditlog.record(db,'client.create',f.get('id','').strip(),CLIENT_PROBLEMS.get(reply.get('error'),'Not created.'),ok=False)
        return client_problem(reply.get('error'),back='/clients/new')
    auditlog.record(db,'client.create',reply['client']['id'],note+'. '+('Router reloaded.' if reply['reload'].get('applied') else 'Not yet applied to the router.'))
    return key_page('New client key',reply['client']['id'],reply['key'],reply['reload'])

def activity_block(client_id,csrf,activity):
    if activity and client_id in activity:
        a=activity[client_id]
        body=f'<p>Last request: {escape(when(a.get("last_used_at")))}. Spent today: ${a.get("spent_today_usd",0):.4f} of ${a.get("daily_target_usd",0):.2f} target.</p>'
    else:
        body=''
    return body+f"""<form method=post action=/clients/{escape(client_id)}/activity>{hidden(csrf)}
    <label>Router admin key{ADMIN_FIELD.replace('>',' required>')}</label><button>Show last used and spend</button></form>"""

@app.get('/clients/{client_id}')
async def client_detail(req:Request,client_id:str):
    row=private(req)
    if not row:return signin()
    result=await asyncio.to_thread(clientwriter,{'op':'list'})
    client=next((c for c in result.get('clients',[]) if c['id']==client_id),None)
    if client is None:return client_problem('unknown_client',404)
    # Works without typing a key only when the operator gave the writer an admin key file.
    act=await asyncio.to_thread(clientwriter,{'op':'activity'})
    csrf=hidden(row[0]); cid=escape(client_id)
    summary=table(['Lanes','Premium','Daily target USD','Sensitive-cleared','Status','Key fingerprint','Created','Last rotated'],[(', '.join(client['lanes']),'Yes' if client['premium_allowed'] else 'No',client['daily_target_usd'],', '.join(client['sensitive_cleared_providers']) or 'None','Disabled' if client['disabled'] else 'Active',client['fingerprint'],when(client['created_at']) if client['created_at'] else '—',when(client['rotated_at']) if client['rotated_at'] else 'Never')])
    if client['overlap_until']:summary+=f'<p>The previous key still works until {escape(when(client["overlap_until"]))}.</p>'
    admin_optional=f'<label>Router admin key (optional, applies right away){ADMIN_FIELD}</label>'
    rotate=f"""<h2>Rotate key</h2><form method=post action=/clients/{cid}/rotate>{csrf}
    <label>Keep the old key working for (minutes, 0 = replace immediately)<input name=overlap_minutes value=0 inputmode=numeric></label>{admin_optional}<button>Rotate and show new key</button></form>"""
    toggle='enable' if client['disabled'] else 'disable'
    state=f"""<h2>{toggle.capitalize()} client</h2><form method=post action=/clients/{cid}/{toggle}>{csrf}{admin_optional}<button>{toggle.capitalize()}</button></form>"""
    test=f"""<h2>Test this client</h2><p>Asks the router which model it would pick for this client. No model is called and nothing is spent.</p><form method=post action=/clients/{cid}/test>{csrf}<label>Router admin key{ADMIN_FIELD.replace('>',' required>')}</label><button>Test</button></form>"""
    delete=f"""<h2>Delete client</h2><form method=post action=/clients/{cid}/delete>{csrf}<label>Type {cid} to confirm<input name=confirm autocomplete=off required></label>{admin_optional}<button>Delete client</button></form>"""
    activity=activity_block(client_id,row[0],act.get('activity') if act.get('ok') else None)
    return page('Client '+client_id,nav('/clients')+'<p><a href=/clients>All clients</a></p>'+summary+'<h2>Activity</h2>'+activity+test+rotate+state+delete)

async def client_action(req,client_id,operation):
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed
    f=signed[2]
    message={'op':operation,'id':client_id,'admin_key':f.get('admin_key','').strip()}
    if operation=='rotate':message['overlap_minutes']=f.get('overlap_minutes','0').strip() or '0'
    if operation=='delete':message['confirm']=f.get('confirm','').strip()
    reply=await asyncio.to_thread(clientwriter,message)
    if operation in ('rotate','disable','enable','delete'):
        # What changed, never the key or the admin key.
        if reply.get('ok'):
            detail=('Old key kept for '+message['overlap_minutes']+' min. ' if operation=='rotate' and message['overlap_minutes']!='0' else '')
            detail+='Router reloaded.' if (reply.get('reload') or {}).get('applied') else 'Not yet applied to the router.'
        else:
            detail=CLIENT_PROBLEMS.get(reply.get('error'),'Not changed.')
        auditlog.record(db,f'client.{operation}',client_id,detail,ok=bool(reply.get('ok')))
    return message,reply

@app.post('/clients/{client_id}/rotate')
async def client_rotate(req:Request,client_id:str):
    out=await client_action(req,client_id,'rotate')
    if not isinstance(out,tuple):return out
    reply=out[1]
    if not reply.get('ok'):return client_problem(reply.get('error'),back=f'/clients/{client_id}')
    return key_page('Rotated key',client_id,reply['key'],reply['reload'])

async def simple_change(req,client_id,operation,done):
    out=await client_action(req,client_id,operation)
    if not isinstance(out,tuple):return out
    reply=out[1]
    if not reply.get('ok'):return client_problem(reply.get('error'),back=f'/clients/{client_id}')
    return page('Clients',nav('/clients')+f'<p>{escape(done)} {escape(reload_note(reply["reload"]))}</p><p><a href=/clients>All clients</a></p>')

@app.post('/clients/{client_id}/disable')
async def client_disable(req:Request,client_id:str):
    return await simple_change(req,client_id,'disable',f'{client_id} is disabled and its keys no longer work.')

@app.post('/clients/{client_id}/enable')
async def client_enable(req:Request,client_id:str):
    return await simple_change(req,client_id,'enable',f'{client_id} is enabled.')

@app.post('/clients/{client_id}/delete')
async def client_delete(req:Request,client_id:str):
    return await simple_change(req,client_id,'delete',f'{client_id} is deleted.')

@app.post('/clients/{client_id}/activity')
async def client_activity(req:Request,client_id:str):
    out=await client_action(req,client_id,'activity')
    if not isinstance(out,tuple):return out
    reply=out[1]
    if not reply.get('ok'):return client_problem(reply.get('error'),back=f'/clients/{client_id}')
    a=reply['activity'].get(client_id)
    if a is None:return client_problem('unknown_client',404)
    return page('Clients',nav('/clients')+f'<p>{escape(client_id)} last request: {escape(when(a.get("last_used_at")))}. Spent today ${a.get("spent_today_usd",0):.4f} of ${a.get("daily_target_usd",0):.2f} target.{" Disabled." if a.get("disabled") else ""} The router has not reloaded the client list if this does not match what you expect.</p><p><a href="/clients/{escape(client_id)}">Back</a></p>')

@app.post('/clients/{client_id}/test')
async def client_test(req:Request,client_id:str):
    out=await client_action(req,client_id,'test')
    if not isinstance(out,tuple):return out
    reply=out[1]
    if not reply.get('ok'):return client_problem(reply.get('error'),back=f'/clients/{client_id}')
    d=reply['decision']
    pick=d.get('would_route_to') or {}
    rows=[('Would route to',pick.get('model','No eligible model')),('Provider',pick.get('provider','—')),('Lane',pick.get('lane','—')),
          ('Level',d.get('level','—')),('Task class',d.get('task_class','—')),('Data class',d.get('data_class','—')),
          ('Eligible candidates',len(d.get('candidates') or []))]
    return page('Client test',nav('/clients')+f'<p>The router answered for {escape(client_id)}. No model was called.</p>'+table(['Field','Value'],rows)+f'<p><a href="/clients/{escape(client_id)}">Back</a></p>')


# ---------------------------------------------------------------- provider wizard
# Step 1 pick a preset or define a custom OpenAI-compatible provider, paste the key (saved through the
# key writer only after it listed models). Step 2 tick models. Step 3 review the test cost and confirm;
# the keeper tests each model and adds the ones that pass. Routing rules and the sensitive wall are the
# keeper's, unchanged: free models serve public requests only, paid ones are never sensitive-cleared.
WIZARD_REQUESTS=Path(os.environ.get('KEEPER_WIZARD', str(data / 'wizard.json')))
WIZARD_MAX=50
WIZARD_ROWS=200
wizard_sessions={}

def catalog_diff(new_models, existing_models, provider):
    """Return only the models from new_models that are not already in
    existing_models for the given provider. Each entry is a dict with
    at minimum 'id' and 'provider' keys."""
    have = {(m.get('provider', provider), m.get('model') or m.get('id'))
            for m in existing_models if m.get('provider') == provider}
    seen = set()
    out = []
    for m in new_models:
        ident = m.get('id') or m.get('model', '')
        if not ident or (provider, ident) in have or ident in seen:
            continue
        seen.add(ident)
        out.append(dict(m, provider=provider))
    return out


def wizard_store(sid,data):
    now=time.monotonic()
    for token in [t for t,v in wizard_sessions.items() if v['until']<now]:del wizard_sessions[token]
    while len(wizard_sessions)>=10:del wizard_sessions[min(wizard_sessions,key=lambda t:wizard_sessions[t]['until'])]
    token=secrets.token_urlsafe(16)
    wizard_sessions[token]={**data,'sid':sid,'until':now+1800}
    return token

def wizard_get(sid,token):
    entry=wizard_sessions.get(token)
    if not entry or entry['until']<time.monotonic() or not hmac.compare_digest(entry['sid'],sid):return None
    return entry

def usable_key(key):
    return isinstance(key,str) and 8<=len(key)<=2048 and key.isascii() and key.isprintable() and ' ' not in key

def provider_choices(listed):
    """{name: base URL} for every provider the wizard can talk to: custom ones, then
    registry routes' own base URLs, then presets."""
    bases={name:base for name,base in provider_defs.PRESETS.items()}
    try:
        for m in inventory('registry'):
            if m.get('base_url'):bases[m['provider']]=m['base_url']
    except (OSError,ValueError,KeyError):pass
    for k in listed:
        if k.get('custom'):bases[k['provider']]=k['base_url']
    return {k['provider']:bases[k['provider']] for k in listed if k['provider'] in bases}

def probe_models(base,key):
    request=urllib.request.Request(base.rstrip('/')+'/models',headers={'Authorization':'Bearer '+key,'Accept':'application/json','User-Agent':'SovereignRouter-Console/1.0'})
    with urllib.request.build_opener(NoRedirect).open(request,timeout=15) as resp:
        payload=resp.read(5_000_001)
    if len(payload)>5_000_000:raise ValueError('model list too large')
    return provider_defs.parse_models(payload)

def wizard_fail(text,status=400):
    return page('Add a provider',nav('/providers')+f'<p>{escape(text)}</p><p><a href=/providers/wizard>Back</a></p>',status)

@app.get('/providers/wizard/probe-status')
async def wizard_probe_status(req:Request):
    """Probe queue status: shows progress through the wizard probe queue.
    Accessible without authentication (queue counts only, no secrets)."""
    completed=0
    pending=0
    total=0
    for token, session in wizard_sessions.items():
        if session.get('until', 0) < time.monotonic():
            continue
        models = session.get('models', [])
        total += len(models)
        for m in models:
            if m.get('_badge'):
                completed += 1
            else:
                pending += 1
    return PlainTextResponse(json.dumps({
        'status': 'active' if total else 'idle',
        'queue': len(wizard_sessions),
        'total': total,
        'pending': pending,
        'completed': completed,
        'progress': round(completed / total * 100, 1) if total else 0.0,
    }), media_type='application/json')

@app.get('/providers/wizard')
async def wizard_screen(req:Request):
    row=private(req)
    if not row:return signin()
    listed=await asyncio.to_thread(keywriter,{'op':'list'})
    if not listed.get('ok'):return page('Add a provider',nav('/providers')+f'<p>{escape(problem(listed))}</p>',503)
    choices=provider_choices(listed['keys'])
    options=''.join(f'<option value="{escape(n)}">{escape(n)}{" (custom)" if any(k["provider"]==n and k.get("custom") for k in listed["keys"]) else ""}</option>' for n in sorted(choices))
    start=f"""<form method=post action=/providers/wizard/probe>{hidden(row[0])}
    <h2>1. Provider and key</h2>
    <label>Provider <select name=provider required><option value="">Choose a provider</option>{options}<option value=__custom__>Custom OpenAI-compatible provider</option></select></label>
    <fieldset><legend>Custom provider only</legend>
    <label>Name (lowercase letters, digits, hyphens)<input name=name autocomplete=off pattern="[a-z][a-z0-9-]{{1,30}}[a-z0-9]"></label>
    <label>Base URL (https, ends where /models and /chat/completions begin)<input name=base_url autocomplete=off placeholder="https://api.example.com/v1"></label></fieldset>
    <label>API key<input type=password name=key autocomplete=new-password required></label>
    <label>Router admin key (optional, applies the key right away){ADMIN_FIELD}</label>
    <p>The key is used once to list the provider's models. Only if that works is it saved, and it is never shown again.
    Listing models makes no inference request and costs nothing.</p>
    <button>List this provider's models</button></form>"""
    summary=run_summary('Last wizard run',keeper_file(KEEPER_DATA/'last-wizard.json',None))
    return page('Add a provider',nav('/providers')+'<p>Pick a preset or add any OpenAI-compatible provider, tick the models you want, and the keeper tests and adds them. There is no limit on the number of providers.</p>'+start+summary)

@app.post('/providers/wizard/probe')
async def wizard_probe(req:Request):
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed
    sid,_,fields=signed
    listed=await asyncio.to_thread(keywriter,{'op':'list'})
    if not listed.get('ok'):return wizard_fail(problem(listed),503)
    choices=provider_choices(listed['keys'])
    choice=fields.get('provider','')
    key=fields.get('key','').strip()
    custom=choice=='__custom__'
    if custom:
        name=fields.get('name','').strip().lower()
        base=fields.get('base_url','').strip()
        if not provider_defs.valid_name(name) or name in provider_defs.BUILTIN:return wizard_fail(PROBLEMS['invalid_provider_name'])
        if name in choices and choices[name]!=provider_defs.check_base_url(base,resolve=False):return wizard_fail(PROBLEMS['provider_exists'])
    else:
        name,base=choice,choices.get(choice)
        if not base:return wizard_fail('Choose a provider from the list.')
    if not usable_key(key):return wizard_fail(PROBLEMS['invalid_key'])
    base=await asyncio.to_thread(provider_defs.check_base_url,base)
    if base is None:return wizard_fail(PROBLEMS['invalid_base_url'])
    try:
        models=await asyncio.to_thread(probe_models,base,key)
    except HTTPError as e:
        return wizard_fail({401:'The provider rejected the key.',403:'The provider denied access.',404:'The provider has no /models list at that base URL.',429:'Provider rate or quota limit reached.'}.get(e.code,f'The provider returned HTTP {e.code}.'),502)
    except (ValueError,OSError):
        return wizard_fail('Connection failed, or the provider did not return an OpenAI-style model list. Nothing was saved.',502)
    if custom:
        added=await asyncio.to_thread(keywriter,{'op':'provider_add','name':name,'base_url':base,'label':name})
        if not added.get('ok'):
            auditlog.record(db,'key.provider_add',name,problem(added),ok=False)
            return wizard_fail(problem(added))
        auditlog.record(db,'key.provider_add',name,'Custom provider defined: '+base)
    saved=await asyncio.to_thread(keywriter,{'op':'save','provider':name,'key':key})
    if not saved.get('ok'):
        auditlog.record(db,'key.save',name,problem(saved),ok=False)
        return wizard_fail(problem(saved),500)
    auditlog.record(db,'key.save',name,('No change (same key). ' if saved.get('unchanged') else '')+f'Fingerprint {saved["key"].get("fingerprint","—")}. Saved through the provider wizard.')
    admin=fields.get('admin_key','').strip()
    applied=await apply_now(admin) if admin else 'The new key takes effect at the next router reload or restart.'
    token=wizard_store(sid,{'provider':name,'models':models,'note':f'Key {"unchanged" if saved.get("unchanged") else "saved"} (fingerprint {saved["key"].get("fingerprint","—")}). {applied}'})
    return RedirectResponse('/providers/wizard/models?t='+token,303)

def wizard_listing(entry,q='',free_only=False):
    """[(index, listing, kind, configured, free)] for the listings that match the filter."""
    have={m.get('model') for m in inventory('registry') if m['provider']==entry['provider']}
    rows=[]
    for i,m in enumerate(entry['models']):
        if q and q.casefold() not in m['id'].casefold():continue
        free=m['input']==0 and m['output']==0
        if free_only and not free:continue
        rows.append((i,m,model_kind(m['id'],m['capabilities'],{}),m['id'] in have,free))
    return rows

PROBE_REFRESH_SECONDS=5

async def probe_progress(req):
    """(panel html, whether anything is pending), from the probe-status response."""
    status=json.loads((await wizard_probe_status(req)).body)
    if not status['total']:return '<p id=probe-progress><small>No probes running.</small></p>',False
    percent=status['progress']
    panel=(f'<section id=probe-progress><h2>Probe progress</h2><p>Total models queued: <b>{status["total"]}</b> · '
           f'Pending: <b>{status["pending"]}</b> · Completed: <b>{status["completed"]}</b> · <b>{percent}%</b></p>'
           f'<div class=bar role=progressbar aria-label="Probe progress" aria-valuemin=0 aria-valuemax=100 aria-valuenow="{percent}"><i style="width:{percent}%"></i></div>'
           '<p><small>Counts cover the models in open wizard lists. For the keeper\'s test results, see '
           '<a href=/providers/wizard>Last wizard run</a>.</small></p></section>')
    return panel,status['pending']>0

@app.get('/providers/wizard/models')
async def wizard_models(req:Request,t:str='',q:str='',free:str='',watch:str=''):
    row=private(req)
    if not row:return signin()
    entry=wizard_get(session(req)[0],t)
    if not entry:return wizard_fail('That list has expired. Start again.',404)
    progress,pending=await probe_progress(req)
    here='/providers/wizard/models?'+urllib.parse.urlencode({'t':t,'q':q,'free':free})
    if watch=='1':
        # A reload discards unsent ticks, so the refreshing view has no tick form.
        back=f'<p><a href="{escape(here)}">Stop refreshing and tick models</a></p>'
        return page('Choose models',nav('/providers')+f'<p>{escape(entry["provider"])}</p>'+progress+back,
                    refresh=PROBE_REFRESH_SECONDS if pending else None)
    if pending:
        progress+=f'<p><a href="{escape(here+"&watch=1")}">Watch live (refreshes every {PROBE_REFRESH_SECONDS} s)</a>. Ticks you have not sent are cleared.</p>'
    added={m.get('model'):m for m in inventory('registry') if m['provider']==entry['provider']}
    rows=wizard_listing(entry,q.strip()[:80],free=='1')
    body=''
    for i,m,kind,configured,is_free in rows[:WIZARD_ROWS]:
        box='Already added' if configured else f'<input type=checkbox name=s{i} value=1 aria-label="Add {escape(m["id"])}">' if kind=='chat' else escape(kind)
        price='Free' if is_free else f'{money(m["input"])} / {money(m["output"])}' if m['input'] is not None and m['output'] is not None else 'Not listed'
        body+=(f'<tr><td>{box}</td><td>{escape(m["id"])}{badges(added.get(m["id"],{}))}</td><td>{price}</td><td>{escape(m["context"] or "—")}</td>'
               f'<td>{money(test_cost(m["input"],m["output"])) if kind=="chat" and not configured and m["input"] is not None and m["output"] is not None else "—"}</td></tr>')
    shown=f'Showing {min(len(rows),WIZARD_ROWS)} of {len(rows)} matching ({len(entry["models"])} listed). ' + ('Search to narrow the list. ' if len(rows)>WIZARD_ROWS else '')
    search=f"""<form><input type=hidden name=t value="{escape(t)}"><label>Search models<input name=q value="{escape(q)}"></label>
    <label><input type=checkbox name=free value=1 {"checked" if free=="1" else ""}> Free models only</label><button>Filter</button></form>"""
    choose=f"""<form method=post action=/providers/wizard/review>{hidden(row[0])}<input type=hidden name=t value="{escape(t)}">
    <input type=hidden name=q value="{escape(q)}"><input type=hidden name=free value="{escape(free)}">
    <div class=scroll><table><thead><tr><th>Add</th><th>Model</th><th>Input / output $ per 1M</th><th>Context</th><th>Test cost, about</th></tr></thead><tbody>{body}</tbody></table></div>
    <h3>Lane</h3><label><select name=lane><option value=auto>Automatic: free models to public-only-free, priced models to paid</option>
    <option value=free>All ticked models are a free tier (public-only-free)</option><option value=paid>All ticked models are paid</option></select></label>
    <p><small>Models with no listed price need one: input and output USD per million tokens, used for every ticked model that lists none.</small></p>
    <label>Input $/1M<input name=fallback_input inputmode=decimal autocomplete=off></label>
    <label>Output $/1M<input name=fallback_output inputmode=decimal autocomplete=off></label>
    <button name=action value=review>Review the ticked models</button>
    <button name=action value=allfree>Review all free chat models listed (up to {WIZARD_MAX})</button></form>"""
    return page('Choose models',nav('/providers')+f'<p>{escape(entry["provider"])}: {escape(entry["note"])}</p><p>{shown}Only chat models can be added here. Nothing is switched on until the tests pass.</p>'+progress+search+choose)

def wizard_selection(entry,fields):
    """(rows to add, skipped) from a wizard form. Everything is re-derived from the stored
    listing: the browser only says which entries and which lane."""
    free_only=fields.get('free')=='1'
    visible=wizard_listing(entry,fields.get('q','').strip()[:80],free_only)
    if fields.get('action')=='allfree':
        picked=[x for x in visible if x[4] and x[2]=='chat' and not x[3]]
    else:
        wanted={int(k[1:]) for k in fields if re.fullmatch(r's\d{1,5}',k)}
        picked=[x for x in wizard_listing(entry) if x[0] in wanted and x[2]=='chat' and not x[3]]
    lane=fields.get('lane','auto')
    def fallback(name):
        try:value=float(fields.get(name,''))
        except ValueError:return None
        return value if 0<value<100_000 else None
    fb_in,fb_out=fallback('fallback_input'),fallback('fallback_output')
    rows,skipped=[],[]
    for i,m,kind,configured,is_free in picked[:WIZARD_MAX]:
        free=lane=='free' or (lane=='auto' and is_free)
        price_in,price_out=(0.0,0.0) if free else (m['input'] if m['input'] is not None else fb_in,m['output'] if m['output'] is not None else fb_out)
        if not free and not (price_in and price_out):
            skipped.append((m['id'],'No usable price: enter a fallback price or choose the free tier'))
            continue
        rows.append({'index':i,'model':m['id'],'free':free,'input':price_in,'output':price_out,'context':m['context'],'reasoning':m['reasoning']})
    if len(picked)>WIZARD_MAX:skipped.append((f'{len(picked)-WIZARD_MAX} more','Over the limit of '+str(WIZARD_MAX)+' per batch; add them in another batch'))
    return rows,skipped

async def wizard_review_data(req):
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed,None,None,None
    sid,csrf,fields=signed
    entry=wizard_get(sid,fields.get('t',''))
    if not entry:return wizard_fail('That list has expired. Start again.',404),None,None,None
    rows,skipped=wizard_selection(entry,fields)
    if not rows:
        text='Nothing can be added from that selection.'+''.join(f' {m}: {why}.' for m,why in skipped)
        return wizard_fail(text),None,None,None
    return None,(entry,csrf,fields),rows,skipped

@app.post('/providers/wizard/review')
async def wizard_review(req:Request):
    problem_page,context,rows,skipped=await wizard_review_data(req)
    if problem_page:return problem_page
    entry,csrf,fields=context
    total=sum(test_cost(r['input'],r['output']) for r in rows)
    hiddens=''.join(f'<input type=hidden name=s{r["index"]} value=1>' for r in rows)
    keep=''.join(f'<input type=hidden name={n} value="{escape(fields.get(n,""))}">' for n in ('t','lane','fallback_input','fallback_output'))
    table_rows=[(r['model'],'public-only-free' if r['free'] else 'paid','Free' if r['free'] else f'{money(r["input"])} / {money(r["output"])}',r['context'] or '—',money(test_cost(r['input'],r['output']))) for r in rows]
    confirm=f"""<form method=post action=/providers/wizard/add>{hidden(csrf)}{keep}{hiddens}
    <p>Estimated test cost for all {len(rows)}: <strong>{money(total)}</strong> (free models cost nothing). Each model runs the tool and quality tests.
    A model that passes is switched on. Free ones serve public requests only, paid ones never receive sensitive requests. Failing models are not added.</p>
    <button>Test and add {len(rows)} models</button></form>"""
    skipped_html=('<h2>Left out</h2>'+table(['Model','Why'],skipped)) if skipped else ''
    return page('Review and confirm',nav('/providers')+f'<p>{escape(entry["provider"])}</p>'+table(['Model','Lane','Input / output $ per 1M','Context','Test cost, about'],table_rows)+skipped_html+confirm)

@app.post('/providers/wizard/add')
async def wizard_add(req:Request):
    """Leaf 04: auto-add models, supports both the session-based wizard flow
    and a direct-add API (token + models) for external callers."""
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed
    sid,csrf,fields=signed
    # Direct-add mode: client sends token + models JSON directly
    direct_token=fields.get('token','')
    direct_models=fields.get('models','')
    if direct_token and direct_models:
        try:
            model_ids=json.loads(direct_models)
            if not isinstance(model_ids,list) or not model_ids:
                return PlainTextResponse(json.dumps({'ok':False,'error':'invalid_models'}),400,media_type='application/json')
            queue=[{'id':secrets.token_hex(8),'at':int(time.time()),'provider':'wizard',
                    'models':[{'model':m,'free':False,'input':0,'output':0,'context':None,'reasoning':False} for m in model_ids]}]
            temporary=WIZARD_REQUESTS.with_suffix('.tmp')
            temporary.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(queue))
            temporary.chmod(0o644)
            os.replace(temporary,WIZARD_REQUESTS)
            auditlog.record(db,'models.wizard_queue','wizard',f'{len(model_ids)} models auto-queued')
            return PlainTextResponse(json.dumps({'ok':True,'added':model_ids}),media_type='application/json')
        except (ValueError,TypeError,OSError) as exc:
            return PlainTextResponse(json.dumps({'ok':False,'error':type(exc).__name__}),400,media_type='application/json')
    # Session-based wizard flow (inline of wizard_review_data to avoid double body read)
    entry=wizard_get(sid,fields.get('t',''))
    if not entry:
        return wizard_fail('That list has expired. Start again.',404)
    rows,skipped=wizard_selection(entry,fields)
    if not rows:
        text='Nothing can be added from that selection.'+''.join(f' {m}: {why}.' for m,why in skipped)
        return wizard_fail(text)
    request={'id':secrets.token_hex(8),'at':int(time.time()),'provider':entry['provider'],
             'models':[{k:r[k] for k in ('model','free','input','output','context','reasoning')} for r in rows]}
    queued=keeper_file(WIZARD_REQUESTS,[])
    queued=[q for q in queued if isinstance(q,dict)][-49:]+[request]
    temporary=WIZARD_REQUESTS.with_suffix('.tmp')
    temporary.write_text(json.dumps(queued))
    temporary.chmod(0o644)
    os.replace(temporary,WIZARD_REQUESTS)
    auditlog.record(db,'models.wizard_queue',entry['provider'],f'{len(rows)} models queued for testing: '+', '.join(r['model'] for r in rows[:8])+(' and more' if len(rows)>8 else ''))
    wizard_sessions.pop(fields.get('t',''),None)
    return page('Queued',nav('/providers')+f'<p>{len(rows)} models queued for {escape(entry["provider"])}. Testing starts within a minute; progress shows under "Last wizard run" on <a href=/providers/wizard>Add a provider</a>. Passing models are switched on automatically.</p>')


# ---------------------------------------------------------------- remove a provider
# Reversible by design: the provider's routes are switched off (never deleted; the keeper backs the
# registry up first) and its key moves to <provider>.key.prev. A custom provider's definition is only
# dropped when "forget" is ticked. The owner types the provider name to confirm.
async def removable():
    listed=await asyncio.to_thread(keywriter,{'op':'list'})
    if not listed.get('ok'):return None,listed
    try:models=inventory('registry')
    except (OSError,ValueError,KeyError):models=[]
    on=Counter(m['provider'] for m in models if m.get('enabled',True))
    total=Counter(m['provider'] for m in models)
    rows=[]
    for k in listed['keys']:
        if k['saved'] or total[k['provider']] or k.get('custom'):
            rows.append({'provider':k['provider'],'custom':bool(k.get('custom')),'saved':k['saved'],'routes':total[k['provider']],'enabled':on[k['provider']]})
    return rows,None

@app.get('/providers/remove')
async def remove_screen(req:Request,provider:str=''):
    row=private(req)
    if not row:return signin()
    rows,err=await removable()
    if err:return page('Remove a provider',nav('/providers')+f'<p>{escape(problem(err))}</p>',503)
    chosen=next((r for r in rows if r['provider']==provider),None)
    intro=('<p>Removing a provider switches off every route it has and takes its key out of service. Nothing is deleted: '
           'the routes stay in the registry, switched off, and the key is kept as the previous key so it can be put back. '
           'Clients that use those routes fall through to the next candidate in their lanes. Requests are never blocked by this page.</p>')
    table_rows=[(r['provider'],'Custom' if r['custom'] else 'Built in','Saved' if r['saved'] else 'None',r['routes'],r['enabled']) for r in rows]
    listing=table(['Provider','Kind','Key','Routes','Enabled routes'],table_rows,'No provider has a key or routes.')
    options=''.join(f'<option value="{escape(r["provider"])}"{" selected" if chosen and r["provider"]==provider else ""}>{escape(r["provider"])}</option>' for r in rows)
    form=f"""<h2>Remove one provider</h2><form method=post action=/providers/remove>{hidden(row[0])}
    <label>Provider <select name=provider required><option value="">Choose a provider</option>{options}</select></label>
    <label>Type the provider name to confirm<input name=confirm autocomplete=off required></label>
    <label><input type=checkbox name=forget value=1> Also forget a custom provider's definition (its name and base URL)</label>
    <label>Router admin key (optional, applies the change right away){ADMIN_FIELD}</label>
    <button>Remove this provider</button></form>"""
    return page('Remove a provider',nav('/providers')+intro+listing+form)

@app.post('/providers/remove')
async def remove_provider(req:Request):
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed
    _,_,fields=signed
    name=fields.get('provider','')
    back=lambda text,status=400:page('Remove a provider',nav('/providers')+f'<p>{escape(text)}</p><p><a href=/providers/remove>Back</a></p>',status)
    rows,err=await removable()
    if err:return back(problem(err),503)
    chosen=next((r for r in rows if r['provider']==name),None)
    if not chosen:return back('Choose a provider from the list.')
    if fields.get('confirm','').strip()!=name:
        auditlog.record(db,'key.provider_remove',name,'Not confirmed: the typed name did not match',ok=False)
        return back('The name you typed does not match. Nothing was changed.')
    forget=fields.get('forget')=='1' and chosen['custom']
    done=await asyncio.to_thread(keywriter,{'op':'provider_remove','provider':name,'forget':forget})
    if not done.get('ok'):
        auditlog.record(db,'key.provider_remove',name,problem(done),ok=False)
        return back(problem(done))
    queued=False
    if chosen['enabled']:
        request={'id':secrets.token_hex(8),'at':int(time.time()),'op':'remove_provider','provider':name}
        pending=[q for q in keeper_file(WIZARD_REQUESTS,[]) if isinstance(q,dict)][-49:]+[request]
        temporary=WIZARD_REQUESTS.with_suffix('.tmp')
        temporary.write_text(json.dumps(pending))
        temporary.chmod(0o644)
        os.replace(temporary,WIZARD_REQUESTS)
        queued=True
    auditlog.record(db,'key.provider_remove',name,f'Key taken out of service{" and custom definition forgotten" if forget else ""}.'+(f' {chosen["enabled"]} enabled routes queued to be switched off.' if queued else ' No enabled routes.'))
    admin=fields.get('admin_key','').strip()
    applied=await apply_now(admin) if admin else 'The key change takes effect at the next router reload or restart.'
    routes=f'The keeper switches off {chosen["enabled"]} enabled routes within a minute (see "Last wizard run" on <a href=/providers/wizard>Add a provider</a>); the registry is backed up first and nothing is deleted.' if queued else 'It had no enabled routes.'
    return page('Provider removed',nav('/providers')+f'<p>{escape(name)} is removed from service. {routes}</p><p>{escape(applied)}</p>'
                +'<p>To put it back: save its key again on <a href=/settings/keys>API keys</a> (or restore the previous key) and switch the routes back on.</p>')


# ---------------------------------------------------------------- health, alerts, traces
# Read-only views of what the gateway already knows (/admin/health, /admin/alerts/recent, /admin/traces).
# The router admin key is typed for each view and forwarded once; it is never stored or logged. Traces hold
# routing facts only (client, model, status, tokens, cost, skip reasons), never prompt or reply text.
class NoRedirectOpener(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a):return None

def admin_get(path,key):
    """(ok, data or error text). Short timeout, no redirects, no proxies, body capped."""
    base=os.environ.get('HEALTH_URL','http://192.168.0.166:6075/health').rsplit('/health',1)[0]
    request=urllib.request.Request(base+path,headers={'Authorization':'Bearer '+key,'Accept':'application/json'})
    try:
        with urllib.request.build_opener(NoRedirectOpener,urllib.request.ProxyHandler({})).open(request,timeout=6) as resp:
            return True,json.loads(resp.read(5_000_000))
    except HTTPError as e:
        return False,'The router rejected that admin key.' if e.code==401 else f'The router returned HTTP {e.code}.'
    except (OSError,ValueError):
        return False,'The router could not be reached, or its answer was not readable.'

def view_form(row,action,intro,extra=''):
    return (f'<p>{intro}</p><form method=post action={action} class=filters>{hidden(row[0])}{extra}'
            f'<label>Router admin key<input type=password name=admin_key autocomplete=new-password required></label><button>Load</button></form>')

async def view_data(req,path_for):
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed,None
    _,csrf,fields=signed
    key=fields.get('admin_key','').strip()
    if not usable_key(key):return None,('bad','That does not look like the router admin key.',csrf,fields)
    ok,data=await asyncio.to_thread(admin_get,path_for(fields),key)
    return None,('ok' if ok else 'bad',data,csrf,fields)

def fmt_ts(ts):
    return time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(ts)) if ts else '—'

@app.get('/health')
async def health_screen(req:Request):
    row=private(req)
    if not row:return signin()
    h=HEALTH['data']
    summary='<p class=empty>The gateway could not be read just now.</p>' if not h else ''.join([
        '<div class=cards>',
        f'<div><span>Gateway</span><b>{escape(h.get("version","?"))}</b></div>',
        f'<div><span>Routes</span><b>{escape(h.get("registry_models","?"))}</b></div>',
        f'<div><span>Resting now</span><b>{escape((h.get("breaker") or {}).get("resting_entries","?"))}</b></div>',
        f'<div><span>Alert chain</span><b>{escape((h.get("alert_chain") or {}).get("status","?"))}</b></div></div>'])
    return page('Health',nav('/health')+summary+'<h2>Every route</h2>'+view_form(row,'/health','Shows each enabled route: whether it is resting after errors, its requests and failures in the last 24 hours, average upstream time and when it was last used. Resting routes are tried last, never removed.'))

@app.post('/health')
async def health_load(req:Request):
    early,out=await view_data(req,lambda f:'/admin/health')
    if early:return early
    state,data,csrf,_=out
    if state=='bad':return page('Health',nav('/health')+f'<p>{escape(data)}</p><p><a href=/health>Back</a></p>',502)
    rows=sorted(data['routes'],key=lambda r:(r['resting'] is None,-r['failures_24h'],r['id']))
    body=[(r['id'],r['provider'],r['lane'],('Resting ('+r['resting']+')') if r['resting'] else 'Healthy',r['requests_24h'],r['failures_24h'],
           f'{r["avg_upstream_ms"]} ms' if r['avg_upstream_ms'] is not None else '—',fmt_ts(r['last_request_ts'])) for r in rows]
    resting=sum(1 for r in rows if r['resting'])
    note='' if data.get('enforced') else '<p>The failure breaker is observing only on this router, so no route is ever shown as resting.</p>'
    return page('Health',nav('/health')+f'<p>{len(rows)} enabled routes, {resting} resting. Checked {fmt_ts(data.get("generated_at"))}.</p>{note}'
                +table(['Route','Provider','Lane','State','Requests 24 h','Failures 24 h','Avg upstream','Last request'],body))

@app.get('/alerts')
async def alerts_screen(req:Request):
    row=private(req)
    if not row:return signin()
    h=HEALTH['data']
    chain=(h or {}).get('alert_chain') or {}
    state='The alert chain status could not be read.' if not h else f'Alert chain: {chain.get("status","?")}. Daily targets alert; they never block a request.'
    days='<label>Days<select name=days><option>1</option><option selected>7</option><option>30</option></select></label>'
    return page('Alerts',nav('/alerts')+f'<p>{escape(state)}</p>'+view_form(row,'/alerts','Lists the alerts the router raised (cost warnings, provider spend, emergency level), newest first. Viewing this does not count as the alert-chain check.',days))

@app.post('/alerts')
async def alerts_load(req:Request):
    early,out=await view_data(req,lambda f:'/admin/alerts/recent?days='+str(int(f['days']) if f.get('days','').isdigit() else 7))
    if early:return early
    state,data,_,fields=out
    if state=='bad':return page('Alerts',nav('/alerts')+f'<p>{escape(data)}</p><p><a href=/alerts>Back</a></p>',502)
    rows=[(fmt_ts(a['ts']),a['kind'],a['scope'],a['message']) for a in data['alerts']]
    return page('Alerts',nav('/alerts')+f'<p>{len(rows)} alerts in the last {escape(fields.get("days","7"))} days.</p>'+table(['When','Kind','Scope','Message'],rows,'No alerts in this period.'))

@app.get('/traces')
async def traces_screen(req:Request):
    row=private(req)
    if not row:return signin()
    extra='<label>Client (optional)<input name=client autocomplete=off></label><label>Model id (optional)<input name=model autocomplete=off></label><label><input type=checkbox name=failed value=1> Failures only</label>'
    return page('Traces',nav('/traces')+view_form(row,'/traces','The router\'s most recent routing decisions (last 24 hours, up to 100): who asked, which route answered, why others were skipped, speed, tokens and cost. Prompts and replies are never recorded.',extra))

@app.post('/traces')
async def traces_load(req:Request):
    def path(f):
        q={'limit':100}
        if re.fullmatch(r'[A-Za-z0-9_.:/-]{1,80}',f.get('client','').strip()):q['client']=f['client'].strip()
        if re.fullmatch(r'[A-Za-z0-9_.:/-]{1,120}',f.get('model','').strip()):q['model']=f['model'].strip()
        if f.get('failed')=='1':q['failed']=1
        return '/admin/traces?'+urllib.parse.urlencode(q)
    early,out=await view_data(req,path)
    if early:return early
    state,data,_,_=out
    if state=='bad':return page('Traces',nav('/traces')+f'<p>{escape(data)}</p><p><a href=/traces>Back</a></p>',502)
    rows=[]
    for t in data['traces']:
        lat=t['latency_ms']
        skipped='; '.join(f'{s.get("model","?")}: {s.get("reason","?")}' for s in t['skipped'][:3])+(' …' if len(t['skipped'])>3 else '')
        outcome=str(t['status'])+(' escalated' if t['escalated'] else '')+(' upstream failed' if t['upstream_failure'] else '')
        rows.append((fmt_ts(t['ts']),t['client'],t['model'] or '—',t['lane'] or '—',t['task_class'],outcome,
                     f'{round(lat["upstream"])} ms',f'{t["tokens"]["input"]}/{t["tokens"]["output"]}',f'${t["cost_usd"]:.5f}',skipped or '—'))
    return page('Traces',nav('/traces')+f'<p>{len(rows)} requests, newest first.</p>'+table(['When','Client','Route','Lane','Task','Result','Upstream','Tokens in/out','Cost','Skipped (first 3)'],rows,'No requests match in the last 24 hours.'))


# ---------------------------------------------------------------- setup checklist and help
async def setup_steps():
    """[(done, title, detail, link)] for first-run setup, from what the console can see."""
    steps=[]
    listed=await asyncio.to_thread(keywriter,{'op':'list'})
    keys=[k for k in listed.get('keys',[]) if k.get('saved')] if listed.get('ok') else None
    try:models=inventory('registry')
    except (OSError,ValueError,KeyError):models=None
    try:clients=inventory('clients')
    except (OSError,ValueError,KeyError):clients=None
    steps.append((bool(keys),'Save a provider key','A key lets the router call a provider. It is stored on the router host and never shown again.','/providers/wizard') if keys is not None else (False,'Save a provider key','The key service could not be read just now.','/settings/keys'))
    steps.append((bool(models and any(m.get('enabled',True) for m in models)),'Switch on some models','Pick the models the router may use, free first.','/providers/wizard'))
    steps.append((bool(clients),'Add a client','Each app that calls the router gets its own key and daily target.','/clients/new'))
    h=HEALTH['data']
    steps.append((bool(h and (h.get('alert_chain') or {}).get('status')=='ok'),'Check the alert chain','The router should be polled every 15 minutes so cost alerts can reach you.','/alerts'))
    return steps

async def setup_card():
    steps=await setup_steps()
    if all(s[0] for s in steps):return ''
    items=''.join(f'<li>{"Done" if d else "To do"}: <a href="{l}">{escape(t)}</a> <span>{escape(x)}</span></li>' for d,t,x,l in steps)
    return f'<h2>Get set up</h2><div class=locked><ul>{items}</ul><p><a href=/help>More help</a></p></div>'

@app.get('/help')
async def help_screen(req:Request):
    if not private(req):return signin()
    steps=await setup_steps()
    checklist=table(['Step','State','What it does'],[(t,'Done' if d else 'To do',x) for d,t,x,_ in steps])
    where=table(['I want to','Go to'],[
        ('Add an app that calls the router','Clients > Add a client (the key is shown once)'),
        ('Add a provider or more models','Providers > Add a provider and choose its models'),
        ('Stop using a provider','Providers > Remove a provider (reversible)'),
        ('See which routes are failing','Health'),
        ('Find out why a request went where it did','Traces, or Clients > Test this client'),
        ('Change a cost warning or routing rule','Rules (preview, apply, roll back)'),
        ('See what changed and who did it','Changes'),
        ('Change a provider key or the console password','Settings')])
    words=table(['Term','Meaning'],[
        ('Lane','A group of routes: private-free (no-training providers), public-only-free (free tiers, never sensitive data), paid, premium.'),
        ('Alert only','Daily targets and cost warnings tell you; they never block a request.'),
        ('Resting','A route that is failing is tried last for a while and probed again. It is never removed.'),
        ('Sensitive wall','Sensitive requests only go to routes cleared for them. The console cannot clear a route.'),
        ('Admin key','The router\'s admin key is typed when an action needs it and is never stored by the console.')])
    docs=('<p>Repository documents: <a href="https://github.com/jmason84/sovereignrouter/blob/main/console/README.md">console guide</a>, '
          '<a href="https://github.com/jmason84/sovereignrouter/blob/main/deploy/pipeline/README.md">release pipeline</a>, '
          '<a href="https://github.com/jmason84/sovereignrouter/blob/main/docs/ROUTING-PRINCIPLES.md">routing principles</a>.</p>')
    recovery='<p>Lost the console password: remove the <code>account</code> row in <code>auth.sqlite</code> on the <code>console-data</code> volume and restart; a new <code>/data/initial-password</code> is generated.</p>'
    return page('Help',nav('/help')+'<h2>First-run checklist</h2>'+checklist+'<h2>Where things are</h2>'+where+'<h2>Words used here</h2>'+words+'<h2>Recovery and documents</h2>'+recovery+docs)


# ---------------------------------------------------------------- two-step sign-in and read-only viewer
def owner_only(req):
    """None for the owner; a response for anyone else (a viewer is also stopped by the POST filter)."""
    return None if session_role(req)=='owner' else PlainTextResponse('Only the owner can change this.',403)

@app.get('/settings/two-step')
async def two_step_screen(req:Request):
    row=private(req)
    if not row:return signin()
    if totp_enabled():
        remaining=db.execute("SELECT count(*) FROM recovery").fetchone()[0]
        body=f"""<p>Two-step sign-in is <strong>on</strong>. {remaining} recovery codes left.</p>
        <form method=post action=/settings/two-step/disable>{hidden(row[0])}{PASSWORD_FIELD}
        <label>Authenticator code or a recovery code<input name=code autocomplete=one-time-code required></label><button>Turn two-step sign-in off</button></form>
        <p>Lost both the phone and the recovery codes: on the router host remove the rows from the <code>totp</code> and <code>recovery</code>
        tables in <code>auth.sqlite</code> on the <code>console-data</code> volume, then restart the console.</p>"""
    else:
        body=f"""<p>Two-step sign-in is <strong>off</strong>. Turning it on asks for a 6-digit code from an authenticator app (any app that supports
        time-based codes) every time you sign in. The read-only viewer is not asked.</p>
        <form method=post action=/settings/two-step/start>{hidden(row[0])}{PASSWORD_FIELD}<button>Start setup</button></form>"""
    return page('Two-step sign-in',nav('/settings')+body)

@app.post('/settings/two-step/start')
async def two_step_start(req:Request):
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed
    if owner_only(req):return owner_only(req)
    _,csrf,fields=signed
    failed=password_problem(confirm_password(fields.get('password','')),'/settings/two-step')
    if failed:return failed
    if totp_enabled():return page('Two-step sign-in',nav('/settings')+'<p>Already on.</p>',400)
    secret=base64.b32encode(os.urandom(20)).decode().rstrip('=')
    secret+='='*(-len(secret)%8)
    db.execute("INSERT OR REPLACE INTO totp(id,secret,enabled,last_step) VALUES(1,?,0,0)",(secret,))
    shown=secret.rstrip('=')
    uri='otpauth://totp/Sovereign%20Router:jordan?secret='+shown+'&issuer=Sovereign%20Router'
    return page('Two-step sign-in',nav('/settings')+f"""<p>In your authenticator app add a new account by typing this key (time-based, 6 digits, 30 seconds). It is shown only now.</p>
    <p><code>{escape(shown)}</code></p><p><small>Or open this link on the phone: {escape(uri)}</small></p>
    <form method=post action=/settings/two-step/enable>{hidden(csrf)}<label>The 6-digit code it shows<input name=code inputmode=numeric autocomplete=one-time-code required></label><button>Turn on</button></form>""")

@app.post('/settings/two-step/enable')
async def two_step_enable(req:Request):
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed
    if owner_only(req):return owner_only(req)
    if not check_totp(signed[2].get('code',''),pending=True):
        auditlog.record(db,'auth.two_step_enable','jordan','Setup code did not match',ok=False)
        return page('Two-step sign-in',nav('/settings')+'<p>That code did not match. Nothing was turned on. <a href=/settings/two-step>Start again</a></p>',400)
    codes=[f'{secrets.token_hex(5)}' for _ in range(8)]
    db.execute("UPDATE totp SET enabled=1 WHERE id=1")
    db.execute("DELETE FROM recovery")
    for c in codes:db.execute("INSERT INTO recovery VALUES(?)",(recovery_hash(c),))
    auditlog.record(db,'auth.two_step_enable','jordan','Two-step sign-in turned on; 8 recovery codes issued.')
    shown=''.join(f'<li><code>{c[:5]}-{c[5:]}</code></li>' for c in codes)
    return page('Two-step sign-in',nav('/settings')+f'<p>Two-step sign-in is on. Save these recovery codes somewhere safe. Each works once, and they are not shown again.</p><ul>{shown}</ul>')

@app.post('/settings/two-step/disable')
async def two_step_disable(req:Request):
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed
    if owner_only(req):return owner_only(req)
    fields=signed[2]
    failed=password_problem(confirm_password(fields.get('password','')),'/settings/two-step')
    if failed:return failed
    if not use_code(fields.get('code','')):
        auditlog.record(db,'auth.two_step_disable','jordan','Code did not match',ok=False)
        return page('Two-step sign-in',nav('/settings')+'<p>That code did not match. Nothing changed.</p>',400)
    db.execute("DELETE FROM totp");db.execute("DELETE FROM recovery")
    auditlog.record(db,'auth.two_step_disable','jordan','Two-step sign-in turned off.')
    return page('Two-step sign-in',nav('/settings')+'<p>Two-step sign-in is off.</p>')

@app.get('/settings/viewer')
async def viewer_screen(req:Request):
    row=private(req)
    if not row:return signin()
    exists=db.execute("SELECT 1 FROM viewer").fetchone()
    intro='<p>A viewer signs in with the username <code>viewer</code> and the password you set here. They can open every page and change nothing: every change, key, client or rule request is refused. They are not asked for a code.</p>'
    form_=f"""<form method=post action=/settings/viewer/set>{hidden(row[0])}{PASSWORD_FIELD}
    <label>Viewer password (12 characters or more)<input type=password name=new autocomplete=new-password minlength=12 required></label>
    <button>{"Change the viewer password" if exists else "Create the viewer"}</button></form>"""
    remove=f"""<form method=post action=/settings/viewer/remove>{hidden(row[0])}{PASSWORD_FIELD}<button>Remove the viewer</button></form>""" if exists else ''
    return page('Read-only viewer',nav('/settings')+intro+f'<p>Viewer: <strong>{"exists" if exists else "not set up"}</strong>.</p>'+form_+remove)

@app.post('/settings/viewer/set')
async def viewer_set(req:Request):
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed
    if owner_only(req):return owner_only(req)
    fields=signed[2]
    failed=password_problem(confirm_password(fields.get('password','')),'/settings/viewer')
    if failed:return failed
    new=fields.get('new','')
    if len(new)<12:return page('Read-only viewer',nav('/settings')+'<p>The viewer password must be 12 characters or more.</p>',400)
    salt=os.urandom(16)
    db.execute("INSERT OR REPLACE INTO viewer(id,salt,digest) VALUES(1,?,?)",(salt,digest(new,salt)))
    db.execute("DELETE FROM sessions WHERE role='viewer'")
    auditlog.record(db,'auth.viewer_set','viewer','Read-only viewer created or password changed; viewer sessions ended.')
    return page('Read-only viewer',nav('/settings')+'<p>Saved. The viewer can sign in as <code>viewer</code> with that password.</p>')

@app.post('/settings/viewer/remove')
async def viewer_remove(req:Request):
    signed=await signed_form(req)
    if not isinstance(signed,tuple):return signed
    if owner_only(req):return owner_only(req)
    failed=password_problem(confirm_password(signed[2].get('password','')),'/settings/viewer')
    if failed:return failed
    db.execute("DELETE FROM viewer");db.execute("DELETE FROM sessions WHERE role='viewer'")
    auditlog.record(db,'auth.viewer_remove','viewer','Read-only viewer removed.')
    return page('Read-only viewer',nav('/settings')+'<p>The viewer is removed and signed out.</p>')
