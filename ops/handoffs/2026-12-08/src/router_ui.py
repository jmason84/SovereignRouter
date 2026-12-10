"""Read-only Sovereign Router operator console."""
import hashlib
import hmac
import html
import json
import os
import secrets
import sqlite3
import time
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, PlainTextResponse

os.umask(0o077)
data = Path(os.environ.get("UI_DATA", "/data"))
db = sqlite3.connect(data / "auth.sqlite", isolation_level=None)
db.executescript("""
CREATE TABLE IF NOT EXISTS account (id INTEGER PRIMARY KEY, salt BLOB, digest BLOB);
CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, csrf TEXT, created INTEGER, seen INTEGER);
CREATE TABLE IF NOT EXISTS failures (at INTEGER);
""")
def digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=1, maxmem=64*1024**2)

if not db.execute("SELECT 1 FROM account").fetchone():
    password_file = data / "initial-password"
    if not password_file.exists():
        password_file.write_text(secrets.token_urlsafe(30))
    salt = os.urandom(16)
    db.execute("INSERT INTO account VALUES(1,?,?)", (salt, digest(password_file.read_text().strip(), salt)))

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
origin = "https://router.launchcollective.org"
cookie = "__Host-router"
def page(title, content, status=200):
    return HTMLResponse(f"""<!doctype html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>{title} | Sovereign Router</title>
<style>body{{background:#101820;color:#edf2ef;font:1rem/1.6 system-ui;margin:8vh auto;padding:1.5rem;max-width:76rem}}main{{border-top:3px solid #81c9ae}}input,button{{display:block;font:inherit;padding:.55rem;margin-bottom:1rem}}button{{cursor:pointer}}small{{color:#a4bab2}}nav{{display:flex;flex-wrap:wrap;gap:1rem;margin:1rem 0 2rem}}a{{color:#9de2c9}}table{{border-collapse:collapse;width:100%}}td,th{{text-align:left;padding:.6rem;border-bottom:1px solid #34434c}}.scroll{{overflow:auto}}select{{padding:.5rem}}label{{display:block}}dl{{display:flex;flex-wrap:wrap;align-items:center;gap:.7rem}}dd{{margin:0 2rem 0 0;font-weight:700}}</style>
<main><small>Launch Collective</small><h1>{title}</h1>{content}</main></html>""",status)

@app.middleware("http")
async def headers(req, call):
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

async def form(req):
    if req.headers.get("origin") != origin or req.headers.get("content-type","").split(";")[0] != "application/x-www-form-urlencoded":
        return {}
    body = bytearray()
    async for chunk in req.stream():
        if len(body)+len(chunk)>4096:
            return {}
        body.extend(chunk)
    return {k:v[0] for k,v in parse_qs(body.decode(errors="replace")).items()}

@app.get("/login")
def login_form():
    return page("Sovereign Router",'<form method=post action="/login"><label>Username<input name=username autocomplete=username required></label><label>Password<input type=password name=password autocomplete=current-password required></label><button>Sign in</button></form>')

@app.post("/login")
async def login(req:Request):
    values = await form(req)
    if not values:
        return PlainTextResponse("Invalid form",403)
    now=int(time.time())
    db.execute("DELETE FROM failures WHERE at<?",(now-300,))
    if db.execute("SELECT count(*) FROM failures").fetchone()[0]>=10:
        return PlainTextResponse("Try again in five minutes",429)
    salt,expected=db.execute("SELECT salt,digest FROM account").fetchone()
    if not hmac.compare_digest(digest(values.get("password",""),salt),expected) or values.get("username")!="jordan":
        db.execute("INSERT INTO failures VALUES(?)",(now,))
        return page("Sign-in failed",'<a href="/login">Try again</a>',401)
    token=secrets.token_urlsafe(32)
    db.execute("INSERT INTO sessions VALUES(?,?,?,?)",(hashlib.sha256(token.encode()).hexdigest(),secrets.token_urlsafe(32),now,now))
    resp=RedirectResponse("/",303)
    resp.set_cookie(cookie,token,max_age=43200,secure=True,httponly=True,samesite="strict",path="/")
    return resp

@app.get("/")
async def dashboard(req:Request):
    _,row=session(req)
    if not row:
        return RedirectResponse("/login",303)
    import asyncio
    def metrics():
        with urllib.request.urlopen("http://192.168.0.166:9465/metrics", timeout=5) as response:
            lines=response.read(4*1024*1024).decode().splitlines()
        labels={"sovereign_requests_today":"Requests today","sovereign_tokens_today":"Tokens today","sovereign_exporter_up":"Exporter up"}
        values={}
        for line in lines:
            parts=line.rsplit(None,1)
            if len(parts)!=2:
                continue
            name=parts[0].split("{",1)[0]
            if name in labels:
                values[name]=values.get(name,0)+float(parts[1])
        cards=[]
        for name,label in labels.items():
            value=values.get(name)
            display="Unavailable" if value is None else f"{value:,.0f}"
            if name=="sovereign_exporter_up":
                label="Metrics exporter"
                if value is not None:
                    display="Online" if value==1 else "Offline"
            cards.append(f"<dt>{label}</dt><dd>{display}</dd>")
        return "<dl>"+''.join(cards)+"</dl>"
    try:
        content=await asyncio.to_thread(metrics)
    except (OSError, ValueError):
        content="<p>Router metrics temporarily unavailable.</p>"
    return page("Router dashboard",nav()+content+f'<form method=post action=/logout><input type=hidden name=csrf value="{row[0]}"><button>Sign out</button></form>')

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
from urllib.error import HTTPError, URLError
import asyncio

def nav():
    return '<nav aria-label="Main">'+''.join(f'<a href="{url}">{label}</a>' for url,label in [('/','Overview'),('/providers','Providers'),('/review','Route review'),('/models','Models'),('/clients','Clients'),('/observability','Observability')])+'</nav>'

def escape(value):
    return html.escape(str(value),quote=True)

def table(headers,rows):
    return '<div class=scroll><table><thead><tr>'+''.join(f'<th>{escape(x)}</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join(f'<td>{escape(x)}</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table></div>'

def inventory(name):
    return json.loads(Path('/inventory',name+'.json').read_text())[name if name=='clients' else 'models']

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
    request=urllib.request.Request('https://models.dev/api.json',headers={'User-Agent':'SovereignRouter-Console/1.0'})
    with urllib.request.urlopen(request,timeout=8) as response:
        payload=response.read(32*1024*1024+1)
    if len(payload)>32*1024*1024:
        raise ValueError("Catalog too large")
    catalog=json.loads(payload)
    if not isinstance(catalog,dict):raise ValueError("Invalid catalog")
    catalog_cache.update(data=catalog,until=time.monotonic()+3600)
    return catalog

async def catalog_data():
    try:return await asyncio.to_thread(public_catalog)
    except (ValueError,OSError):return {}

@app.get('/catalog')
async def catalog_screen(req:Request,provider:str='mistral'):
    if not private(req):return signin()
    entries=(await catalog_data()).get(provider,{}).get('models',{})
    routes={m.get('model') for m in inventory('registry') if m['provider']==provider}
    options=''.join(f'<option {"selected" if k==provider else ""}>{escape(k)}</option>' for k in sorted({m['provider'] for m in inventory('registry')}))
    form=f'<form><label>Provider <select name=provider>{options}</select></label><button>Show catalog</button></form>'
    rows=[(k,m.get('name',k),', '.join(m.get('modalities',{}).get('output',[])),m.get('status','—'),'Exact ID configured' if k in routes else 'No exact ID match') for k,m in sorted(entries.items())]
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
    probe=f"""<h2>Check a provider connection</h2><form method=post action="/providers/probe">
    <input type=hidden name=csrf value="{row[0]}"><label>Provider <select name=provider>{options}</select></label>
    <label>Provider API key<input required type=password name=key autocomplete=off></label>
    <p>The key is used once to list models. This check makes no inference request and saves no key.</p><button>Test and discover models</button></form>"""
    return page('Providers',nav()+'<p><a href=/catalog>Browse public model catalogs</a></p>'+table(['Provider','Public catalog (models.dev)','Configured routes','Enabled routes','Lanes'],rows)+probe)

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
async def models(req:Request,q:str='',provider:str=''):
    if not private(req):return signin()
    entries=inventory('registry')
    options='<option value="">All providers</option>'+''.join(f'<option {"selected" if k==provider else ""}>{escape(k)}</option>' for k in sorted({m['provider'] for m in entries}))
    controls=f'<form><label>Search models<input name=q value="{escape(q)}"></label><label>Provider <select name=provider>{options}</select></label><button>Filter</button></form>'
    rows=[(m['id'],m['provider'],m.get('lane',''), 'Enabled' if m.get('enabled',True) else 'Disabled',m.get('context_tokens','—'),m.get('input_usd_per_million','—'),m.get('output_usd_per_million','—'),m.get('price_confidence','—'),m.get('verified_until','—')) for m in entries if (not provider or provider==m['provider']) and q.casefold() in m['id'].casefold()]
    return page('Models',nav()+controls+f'<p>{len(rows)} matching routes</p>'+table(['Model','Provider','Lane','Status','Context','Input $/1M','Output $/1M','Price confidence','Verified until'],rows))

@app.get('/clients')
async def clients_screen(req:Request):
    if not private(req):return signin()
    rows=[(c['id'],', '.join(c.get('lanes',[])),c.get('daily_target_usd','—'),'Yes' if c.get('premium_allowed') else 'No',', '.join(c.get('sensitive_cleared_providers',[])) or 'None') for c in inventory('clients')]
    return page('Clients',nav()+table(['Client','Lanes','Daily target USD (alert only)','Premium','Sensitive-cleared providers'],rows))

@app.get('/observability')
async def observability(req:Request):
    if not private(req):return signin()
    return page('Observability',nav()+'<p><a href="https://grafana.launchcollective.org/">Open Grafana dashboards</a></p>')

@app.get('/review')
async def review_screen(req:Request,provider:str='mistral'):
    if not private(req):return signin()
    try:report=json.loads(Path('/discovery/review.json').read_text())
    except (ValueError,OSError):return page('Route review',nav()+'<p>Discovery results are pending.</p>')
    providers=report['providers']
    options=''.join(f'<option {"selected" if x["provider"]==provider else ""}>{escape(x["provider"])}</option>' for x in providers)
    form=f'<form><label>Provider <select name=provider>{options}</select></label><button>Show candidates</button></form>'
    data=next((x for x in providers if x['provider']==provider),None)
    if data is None:return page('Route review',nav()+form,404)
    rows=[(m['id'],m['evidence'],'Pending review') for m in data['models'] if not m['configured']]
    content=f"<p>{escape(data['status'])}. {len(data['models'])} listed; {len(rows)} candidates. Inference has not been tested.</p>"
    return page('Route review',nav()+form+content+table(['Model ID','Evidence','Route status'],rows))
