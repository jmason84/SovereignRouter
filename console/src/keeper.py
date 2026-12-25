"""Model keeper: keeps the router's model list stocked and fresh.

Once a day it scans every provider, re-tests routes about to expire, and tests
new free models. A free model that passes is switched on for public requests
only. Paid models are never added on its own: it lists them for approval in the
console, and tests and adds the ones approved there.

Tests run through a private, throwaway copy of the gateway holding just the
model under test, so request shaping and validation match production while
production state is never touched. Model-written code is graded elsewhere
(grader.py). Provider keys are read here and never written or logged.
"""
import json
import os
import re
import secrets
import stat
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

if Path('/app/gateway.py').exists():  # the router image keeps its modules here
    sys.path.insert(0, '/app')

from fastapi.testclient import TestClient

import quality_battery
import tooling_battery
from clients import sha256_hex
from gateway import GatewayConfig, create_app
import providers
from kinds import CATALOG_NAMES, fetch_catalog, model_kind, test_cost
from registry import PROVIDER_BASE_URLS, load_registry, validate_entry

# Leaf 03: probe pipeline integration
import probe_pipeline
from probe_pipeline import PROBE_BUDGET, check_budget, probe_new_entry, run_probe, validate_probe_block  # noqa: F401


def env_path(name, default):
    return Path(os.environ.get(name, default))


REGISTRY = env_path('KEEPER_REGISTRY', '/inventory/registry.json')
ATOMIC_REGISTRY = os.environ.get('KEEPER_ATOMIC_REGISTRY') == '1'
KEY_DIR = env_path('KEEPER_KEYS', '/run/provider-keys')
REVIEW = env_path('KEEPER_REVIEW', '/out/review.json')
DATA = env_path('KEEPER_DATA', '/keeper')
APPROVALS = env_path('KEEPER_APPROVALS', '/requests/approvals.json')
WIZARD = env_path('KEEPER_WIZARD', '/requests/wizard.json')
GRADE_IN = env_path('GRADE_IN', '/grade-in')
GRADE_OUT = env_path('GRADE_OUT', '/grade-out')

NEW_FREE_PER_RUN = int(os.environ.get('KEEPER_NEW_FREE', '12'))
RETEST_WITHIN_DAYS = int(os.environ.get('KEEPER_RETEST_DAYS', '7'))
PAID_RETEST_DAILY_USD = float(os.environ.get('KEEPER_PAID_USD', '1.0'))
PACE = float(os.environ.get('KEEPER_PACE', '3'))
PROVIDER_PACE = {'cerebras': 13.0}
# Daily run starts just after the 00:00 UTC free-pool resets (Cloudflare
# neurons, OpenRouter free pool): production exhausts Cloudflare's daily
# allocation by ~00:16-00:21 UTC, so probes must land in the first
# minutes. UTC-explicit so container TZ cannot drift it (the old 03:20
# Denver run probed Cloudflare ten hours after its allocation was gone).
RUN_AT_UTC = os.environ.get('KEEPER_RUN_AT_UTC', '00:10')
# Providers whose free quota resets daily at 00:00 UTC: probed first.
DAILY_RESET_PROVIDERS = ('cloudflare', 'openrouter')
# 429 probe retries: backoff seconds, honoring Retry-After when sent.
# Bounded per measured model so a congested battery cannot stall the run.
PROBE_429_BACKOFF = (60.0, 300.0)
GIVE_UP_AFTER = 5          # consecutive failed calls
PASSING_CHAT = 3
WIZARD_MAX_MODELS = 50  # per request
META_ROUTERS = re.compile(r'^(openrouter/(auto|free)|kilo-auto/|orcarouter/(auto|free))|free-router')


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=1))
    os.replace(temporary, path)


def log(message):
    print(time.strftime('%F %T ') + message, flush=True)


def provider_keys():
    return {f.stem: f.read_text().strip() for f in KEY_DIR.glob('*.key') if f.is_file()}


def registry_models():
    return json.loads(REGISTRY.read_text())['models']


def update_registry(change):
    """Validate a change and back up the preceding registry before publishing."""
    original = REGISTRY.read_text()
    data = json.loads(original)
    change(data['models'])
    text = json.dumps(data, indent=2) + '\n'
    backups = DATA / 'backups'
    backups.mkdir(parents=True, exist_ok=True)
    candidate = DATA / 'registry.candidate.json'
    candidate.write_text(text)
    load_registry(candidate)
    (backups / f'registry-{time.strftime("%Y%m%d-%H%M%S")}-{secrets.token_hex(2)}.json').write_text(original)
    for old in sorted(backups.glob('registry-*.json'))[:-60]:
        old.unlink()
    if ATOMIC_REGISTRY:
        publish_registry(text)
        return
    # Keep the historical file-bind layout compatible until its migration.
    with open(REGISTRY, 'w') as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())


def publish_registry(text):
    mode = stat.S_IMODE(REGISTRY.stat().st_mode)
    with tempfile.NamedTemporaryFile(
        mode='w', encoding='utf-8', dir=REGISTRY.parent, prefix='.registry-', delete=False,
    ) as temporary:
        path = Path(temporary.name)
        try:
            os.fchmod(temporary.fileno(), mode)
            temporary.write(text)
            temporary.flush()
            os.fsync(temporary.fileno())
            os.replace(path, REGISTRY)
        finally:
            path.unlink(missing_ok=True)
    directory = os.open(REGISTRY.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


# ----------------------------------------------------------------------
# which listings are new, free, or priced
# ----------------------------------------------------------------------
def is_free(provider, model, listing):
    if provider in ('openrouter', 'kilo'):
        return listing.get('input') == 0 and listing.get('output') == 0
    if provider == 'unorouter':
        return model.endswith(':free')
    if provider == 'orcarouter':
        return model.endswith((':free', '-free'))
    return provider == 'nvidia'  # free developer tier, as already registered


def plain_name(model):
    return re.sub(r'(:free|-free)$', '', model.rsplit('/', 1)[-1].casefold())


def candidates(review, models, catalog):
    """Chat models the providers list that the router does not have."""
    have = {(m['provider'], m['model']) for m in models}
    found = []
    for block in review.get('providers', []):
        provider = block['provider']
        base = block.get('base') or PROVIDER_BASE_URLS.get(provider)
        cards = catalog.get(CATALOG_NAMES.get(provider, provider), {}).get('models', {})
        for listing in block.get('models', []):
            model = listing['id']
            if listing.get('configured') or (provider, model) in have or not base:
                continue
            card = cards.get(model, {})
            if model_kind(model, listing.get('capabilities') or {}, card) != 'chat':
                continue
            if listing.get('modalities') and 'text' not in listing['modalities']:
                continue
            if META_ROUTERS.search(model):
                continue
            free = is_free(provider, model, listing)
            cost = card.get('cost', {})
            price_in = 0.0 if free else listing.get('input') if listing.get('input') is not None else cost.get('input')
            price_out = 0.0 if free else listing.get('output') if listing.get('output') is not None else cost.get('output')
            found.append({'provider': provider, 'model': model, 'base': base, 'free': free,
                          'input': price_in, 'output': price_out,
                          'context': listing.get('context') or card.get('limit', {}).get('context'),
                          'reasoning': bool(listing.get('reasoning') or card.get('reasoning'))})
    return found


def key_of(c):
    return f"{c['provider']}|{c['model']}"


def pick_free(found, models, state, limit, today):
    """Models we do not already serve for free come first; providers take turns."""
    served = {plain_name(m['model']) for m in models
              if m.get('enabled', True) and not m.get('input_usd_per_million')}
    queues = {}
    for c in found:
        if not c['free'] or state['tested'].get(key_of(c), {}).get('retry_after', '') > today:
            continue
        queues.setdefault(c['provider'], []).append(c)
    for queue in queues.values():
        queue.sort(key=lambda c: (plain_name(c['model']) in served, -(c['context'] or 0), c['model']))
    picked, names = [], set()
    while len(picked) < limit and any(queues.values()):
        for provider in sorted(queues, key=lambda p: (
                DAILY_RESET_PROVIDERS.index(p)
                if p in DAILY_RESET_PROVIDERS else len(DAILY_RESET_PROVIDERS), p)):
            while queues[provider]:
                c = queues[provider].pop(0)
                if plain_name(c['model']) not in names:
                    picked.append(c)
                    names.add(plain_name(c['model']))
                    break
            if len(picked) >= limit:
                break
    return picked


def paid_queue(found, models):
    """One row per paid model name not already configured: its cheapest route."""
    have = {plain_name(m['model']) for m in models}
    best = {}
    for c in found:
        if c['free'] or not c['input'] or not c['output'] or plain_name(c['model']) in have:
            continue
        name = plain_name(c['model'])
        if name not in best or c['input'] + c['output'] < best[name]['input'] + best[name]['output']:
            best[name] = c
    return sorted(({'key': key_of(c), **c, 'test_usd': round(test_cost(c['input'], c['output']), 3)}
                   for c in best.values()), key=lambda c: (c['input'] + c['output'], c['key']))


def new_entry(c, taken):
    slug = re.sub(r'[^a-z0-9._-]+', '-', c['model'].rsplit('/', 1)[-1].casefold()).strip('-')
    ident = base = f"{c['provider']}/{slug}"
    number = 2
    while ident in taken:
        ident, number = f'{base}-{number}', number + 1
    return {'id': ident, 'provider': c['provider'], 'model': c['model'], 'base_url': c['base'],
            'lane': 'public-only-free' if c['free'] else 'paid', 'quality': {'chat': 3},
            'context_tokens': int(c['context'] or 8192), 'reasoning': c['reasoning'],
            'input_usd_per_million': float(c['input'] or 0), 'output_usd_per_million': float(c['output'] or 0),
            'price_source': 'provider listing or models.dev', 'price_confidence': 'seeded',
            'price_verified_at': date.today().isoformat(),
            'public_data_only': c['free'], 'spillway_sensitive_excluded': True,
            'sensitive_cleared': False, 'enabled': True}


# ----------------------------------------------------------------------
# testing one route
# ----------------------------------------------------------------------
class Unreachable(Exception):
    pass


# Last probe instant per provider, shared across Route objects: pacing
# is per provider, not per model, so same-provider models cannot burst
# past a provider's rate limit back to back.
_PROVIDER_LAST_PROBE: dict[str, float] = {}


class Route:
    """The model under test behind its own private gateway."""

    def __init__(self, client, key, entry):
        self.client, self.key, self.entry = client, key, entry
        self.failures, self.last, self.latencies = 0, 0.0, []
        self.spent = 0.0
        self.probe_429_retries = 0

    def post(self, messages, tools=None):
        while True:
            result = self._post_once(messages, tools)
            if result.get('error') != 'http_429' or \
                    self.probe_429_retries >= len(PROBE_429_BACKOFF):
                return result
            # A 429 is congestion, not evidence about the model: back
            # off (Retry-After wins) and probe again before any verdict.
            backoff = PROBE_429_BACKOFF[self.probe_429_retries]
            retry_after = result.get('retry_after')
            if retry_after:
                backoff = max(backoff, min(float(retry_after), 600.0))
            self.probe_429_retries += 1
            log(f"{self.entry['id']}: http_429, retry "
                f"{self.probe_429_retries}/{len(PROBE_429_BACKOFF)} "
                f"after {backoff:.0f}s")
            time.sleep(backoff)

    def _post_once(self, messages, tools=None):
        provider = self.entry['provider']
        last = max(self.last, _PROVIDER_LAST_PROBE.get(provider, 0.0))
        wait = PROVIDER_PACE.get(provider, PACE) - (time.monotonic() - last)
        if wait > 0:
            time.sleep(wait)
        body = {'model': self.entry['id'], 'messages': messages}
        if tools:
            body['tools'] = tools
        started = time.monotonic()
        try:
            response = self.client.post('/v1/chat/completions', json=body,
                                        headers={'Authorization': f'Bearer {self.key}'})
            data = response.json()
            status = response.status_code
        except Exception as error:
            response, data, status = None, None, type(error).__name__
        self.last = time.monotonic()
        _PROVIDER_LAST_PROBE[provider] = self.last
        if status != 200:
            self.failures += 1
            if self.failures >= GIVE_UP_AFTER:
                raise Unreachable(f'http_{status}')
            retry_after = None
            if response is not None:
                try:
                    retry_after = float(response.headers.get('retry-after'))
                except (TypeError, ValueError):
                    retry_after = None
            return {'error': f'http_{status}', 'served': None, 'escalated': False,
                    'message': None, 'retry_after': retry_after}
        self.failures = 0
        self.latencies.append((self.last - started) * 1000)
        usage = data.get('usage') or {}
        self.spent += (usage.get('prompt_tokens', 0) * self.entry.get('input_usd_per_million', 0)
                       + usage.get('completion_tokens', 0) * self.entry.get('output_usd_per_million', 0)) / 1e6
        return {'error': None, 'served': response.headers.get('X-Sovereign-Model'),
                'escalated': response.headers.get('X-Sovereign-Escalated') == 'true',
                'message': (data.get('choices') or [{}])[0].get('message')}

    def tool_chat(self, messages, tools, pin):
        r = self.post(messages, tools)
        return {'error': r['error'], 'served_model': r['served'],
                'escalated': r['escalated'], 'message': r['message']}

    def answer(self, messages):
        r = self.post(messages)
        if r['error'] or r['served'] != self.entry['id']:
            outcome = 'failed_validation' if r['escalated'] and not r['error'] else 'no_evidence'
            return {'outcome': outcome, 'error': r['error']}
        return {'outcome': 'answered', 'text': (r['message'] or {}).get('content') or ''}


@contextmanager
def private_gateway(entry, keys):
    under_test = {k: v for k, v in entry.items() if k != 'verified_until'}
    under_test.update(enabled=True, public_data_only=False)
    key = secrets.token_urlsafe(32)
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        (folder / 'registry.json').write_text(json.dumps({'models': [under_test]}))
        (folder / 'clients.json').write_text(json.dumps({'clients': [{
            'id': 'keeper', 'key_sha256': sha256_hex(key), 'default_data_class': 'public',
            'lanes': ['private-free', 'public-only-free', 'paid', 'premium'],
            'premium_allowed': True}]}))
        app = create_app(GatewayConfig(
            state_dir=folder, registry_path=folder / 'registry.json',
            clients_path=folder / 'clients.json', sidecar_url=None, provider_keys=dict(keys)))
        with TestClient(app) as client:
            yield Route(client, key, under_test)


def grade(entry_id, answers, timeout=900):
    """Hand the answers to the grader container and wait for its scores."""
    name = f'{int(time.time())}-{secrets.token_hex(4)}.json'
    write_json(GRADE_IN / name, {'run_id': date.today().isoformat(), 'answers': {entry_id: answers}})
    try:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            graded = read_json(GRADE_OUT / name, None)
            if graded is not None:
                row = graded.get(entry_id, {})
                scores = {k: row.get(k, {}).get('measured') for k in quality_battery.CLASSES}
                return {k: v for k, v in scores.items() if v in (1, 2, 3, 4, 5)}
            time.sleep(3)
        return {}
    finally:
        (GRADE_IN / name).unlink(missing_ok=True)


def measure(entry, keys, grader=grade):
    """{'tooling': n|None, 'chat'.., 'latency': ms, 'spent': usd} or {'unreachable': why}."""
    with private_gateway(entry, keys) as route:
        try:
            first = route.post([{'role': 'user', 'content': 'Reply with the single word: ready'}])
            if first['error']:
                raise Unreachable(first['error'])
            tools = tooling_battery.run_entry(route.tool_chat, entry['id'], date.today().isoformat())
            route.failures = 0
            answers = {}
            for kind in quality_battery.CLASSES:
                for task, messages in quality_battery.tasks_for(kind):
                    answers[f'{kind}:{task}'] = route.answer(messages)
        except Unreachable as why:
            result = {'unreachable': str(why), 'spent': route.spent}
            if str(why) == 'http_429':
                # Congested after backoff retries: quota-blocked, not
                # model-dead. Callers record it inconclusive and retry
                # on a later run instead of judging the model.
                result['quota_blocked'] = True
            return result
        scores = grader(entry['id'], answers)
        return {'tooling': tools['tooling_score'], **scores, 'spent': route.spent,
                'latency': int(statistics.median(route.latencies)) if route.latencies else None}


def stamp(entry, result, today):
    """Write a test's measurements onto a registry entry."""
    until = (date.fromisoformat(today) + timedelta(days=30)).isoformat()
    if result.get('tooling') is not None:
        entry['quality']['tooling'] = result['tooling']
        entry['tooling_source'] = f'tooling-battery:{today}'
    entry['verified_until'] = until


# ----------------------------------------------------------------------
# the jobs
# ----------------------------------------------------------------------
def add_model(c, keys, report, grader, today):
    entry = new_entry(c, {m['id'] for m in registry_models()})
    result = measure(entry, keys, grader)
    row = {'id': entry['id'], 'model': c['model'], 'free': c['free'],
           **{k: v for k, v in result.items() if k != 'spent'}}
    report['spent'] = round(report['spent'] + result.get('spent', 0), 4)
    if result.get('quota_blocked'):
        report['inconclusive'].append(row)
        return 1
    if 'unreachable' in result:
        report['unreachable'].append(row)
        return 3
    if result.get('chat') is None:
        report['inconclusive'].append(row)
        return 3
    if result['chat'] < PASSING_CHAT:
        report['rejected'].append(row)
        return 30
    entry['quality'] = {k: result[k] for k in quality_battery.CLASSES if k in result}
    entry['supports_tools'] = (result.get('tooling') or 0) >= 3
    entry['latency_p50_ms'] = result['latency']
    entry['auto_added'] = today
    entry['notes'] = (f'Added by the model keeper {today}: measured by the tooling and quality '
                      'batteries; provider data terms not reviewed.')
    stamp(entry, result, today)
    validate_entry(entry)
    probe_pipeline.probe_new_entry(entry, today)

    def append(models):
        if not any((m['provider'], m['model']) == (entry['provider'], entry['model']) for m in models):
            models.append(entry)
    update_registry(append)
    report['added'].append(row)
    return 30


def retest(original, keys, report, grader, today):
    result = measure(original, keys, grader)
    report['spent'] = round(report['spent'] + result.get('spent', 0), 4)
    row = {'id': original['id'], **{k: v for k, v in result.items() if k != 'spent'},
           'registered': {k: original['quality'].get(k) for k in quality_battery.CLASSES}}
    auto = bool(original.get('auto_added'))
    measured = result.get('tooling') is not None or (auto and result.get('chat') is not None)
    if 'unreachable' in result or not measured:
        report['not_renewed'].append(row)
        return

    def renew(models):
        for m in models:
            if m['id'] != original['id']:
                continue
            if auto and result.get('chat') is not None:
                # Only the keeper's own scores are replaced; hand-set ones stay.
                m['quality'].update({k: result[k] for k in quality_battery.CLASSES if k in result})
                if result['chat'] < PASSING_CHAT:
                    m['enabled'] = False
            stamp(m, result, today)
    update_registry(renew)
    report['renewed'].append(row)


def due_for_retest(models, today):
    limit = (date.fromisoformat(today) + timedelta(days=RETEST_WITHIN_DAYS)).isoformat()
    due = [m for m in models if m.get('enabled', True) and m.get('verified_until')
           and m['verified_until'] <= limit]
    # Soonest to expire first; among those, cheapest first.
    # Daily-reset pools first: their quota is freshest (and scarcest)
    # in the first minutes after 00:00 UTC, when the run starts.
    return sorted(due, key=lambda m: (
        DAILY_RESET_PROVIDERS.index(m['provider'])
        if m['provider'] in DAILY_RESET_PROVIDERS else len(DAILY_RESET_PROVIDERS),
        m['verified_until'],
        test_cost(m.get('input_usd_per_million'), m.get('output_usd_per_million'))))


def load_state():
    state = read_json(DATA / 'state.json', {})
    for name, empty in (('tested', {}), ('spend', {}), ('approved', {})):
        state.setdefault(name, empty)
    return state


def new_report(kind, today):
    return {'kind': kind, 'date': today, 'started': int(time.time()), 'finished': None,
            'added': [], 'renewed': [], 'rejected': [], 'inconclusive': [],
            'unreachable': [], 'not_renewed': [], 'deferred': [], 'errors': [], 'spent': 0.0}


def guarded(report, label, job):
    try:
        return job()
    except Exception as error:  # one model must never end the run
        report['errors'].append({'id': label, 'error': type(error).__name__})
        log(f'{label}: {type(error).__name__}')


def run_daily(scan=None, grader=grade, catalog=None):
    today = date.today().isoformat()
    state, report = load_state(), new_report('daily', today)
    keys = provider_keys()

    def save():
        write_json(DATA / 'state.json', state)
        write_json(DATA / 'last-run.json', report)

    save()
    # Retests first: daily-reset providers (Cloudflare, OpenRouter) are
    # probed in the first minutes after the 00:00 UTC reset, before the
    # provider scan and before production burns the fresh allocation.
    for entry in due_for_retest(registry_models(), today):
        cost = test_cost(entry.get('input_usd_per_million'), entry.get('output_usd_per_million'))
        if entry['provider'] not in keys:
            report['deferred'].append({'id': entry['id'], 'why': 'no provider key'})
            continue
        if cost and state['spend'].get(today, 0) + cost > PAID_RETEST_DAILY_USD:
            report['deferred'].append({'id': entry['id'], 'why': f'daily paid test limit, about ${cost:.2f}'})
            continue
        log(f"re-testing {entry['id']}")
        before = report['spent']
        guarded(report, entry['id'], lambda: retest(entry, keys, report, grader, today))
        state['spend'][today] = round(state['spend'].get(today, 0) + report['spent'] - before, 4)
        save()

    log('scanning providers')
    if scan is None:
        scan = lambda: subprocess.run([sys.executable, str(Path(__file__).with_name('discovery.py'))],
                                      check=True, timeout=600)
    guarded(report, 'scan', scan)
    review = read_json(REVIEW, {})
    if catalog is None:
        catalog = guarded(report, 'price catalog', fetch_catalog) or {}
    found = candidates(review, registry_models(), catalog)
    write_json(DATA / 'queue.json', paid_queue(found, registry_models()))

    usable = [c for c in found if c['provider'] in keys]
    for c in pick_free(usable, registry_models(), state, NEW_FREE_PER_RUN, today):
        log(f"testing new free model {c['provider']} {c['model']}")
        wait = guarded(report, key_of(c), lambda: add_model(c, keys, report, grader, today)) or 1
        state['tested'][key_of(c)] = {'on': today,
                                      'retry_after': (date.today() + timedelta(days=wait)).isoformat()}
        save()

    state['last_daily'] = today
    report['finished'] = int(time.time())
    save()
    log(f"done: {len(report['added'])} added, {len(report['renewed'])} renewed, ${report['spent']:.2f} spent")
    return report


def run_approvals(grader=grade):
    """Test and add the paid models approved in the console."""
    state = load_state()
    queue = {c['key']: c for c in read_json(DATA / 'queue.json', [])}
    waiting = [a for a in read_json(APPROVALS, [])
               if state['approved'].get(a['key']) != a['at'] and a['key'] in queue]
    if not waiting:
        return None
    today = date.today().isoformat()
    report, keys = new_report('approved', today), provider_keys()
    for approval in waiting:
        c = queue[approval['key']]
        log(f"testing approved model {c['provider']} {c['model']}")
        state['approved'][approval['key']] = approval['at']
        write_json(DATA / 'state.json', state)  # recorded first: never pay twice
        guarded(report, approval['key'], lambda: add_model(c, keys, report, grader, today))
        write_json(DATA / 'last-approved.json', report)
    report['finished'] = int(time.time())
    write_json(DATA / 'last-approved.json', report)
    return report


def provider_base(provider, models):
    """The base URL the keeper trusts: a custom provider's stored URL, a route
    already in the registry, or the preset. Never a value from a request."""
    custom = providers.load_custom(KEY_DIR)
    if provider in custom:
        return custom[provider]['base_url']
    for m in models:
        if m['provider'] == provider and m.get('base_url'):
            return m['base_url']
    return providers.PRESETS.get(provider) or PROVIDER_BASE_URLS.get(provider)


def number(value):
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 100_000
    return float(value) if ok else None


def wizard_candidates(request, models, keys, report):
    """Rows of a provider-wizard request that may be tested, checked again here
    because the request file is written by the console, not by this process."""
    provider = request.get('provider')
    if provider not in providers.BUILTIN + tuple(providers.load_custom(KEY_DIR)):
        report['errors'].append({'id': str(provider)[:40], 'error': 'unknown provider'})
        return []
    base = provider_base(provider, models)
    if provider not in keys or not base:
        report['skipped'].append({'id': provider, 'why': 'no provider key' if base else 'no base URL'})
        return []
    have = {(m['provider'], m['model']) for m in models}
    found = []
    for row in request.get('models', [])[:WIZARD_MAX_MODELS]:
        name = row.get('model') if isinstance(row, dict) else None
        if not isinstance(name, str) or not 0 < len(name) <= 200:
            continue
        label = f'{provider}/{name}'
        price_in, price_out = number(row.get('input')), number(row.get('output'))
        free = row.get('free') is True
        if (provider, name) in have:
            report['skipped'].append({'id': label, 'why': 'already in the registry'})
        elif not free and not (price_in and price_out):
            report['skipped'].append({'id': label, 'why': 'paid model without a price'})
        else:
            context = row.get('context')
            found.append({'provider': provider, 'model': name, 'base': base, 'free': free,
                          'input': 0.0 if free else price_in, 'output': 0.0 if free else price_out,
                          'context': context if isinstance(context, int) and 0 < context < 100_000_000 else None,
                          'reasoning': row.get('reasoning') is True})
    return found


def remove_provider_routes(request, report):
    """Switch off every route of one provider. Nothing is deleted: each route stays in the registry
    (and in the backup taken first) with enabled=false, so switching one back on is a one-line edit."""
    provider = request.get('provider')
    if provider not in providers.BUILTIN + tuple(providers.load_custom(KEY_DIR)):
        report['errors'].append({'id': str(provider)[:40], 'error': 'unknown provider'})
        return
    switched = []

    def change(models):
        for m in models:
            if m.get('provider') == provider and m.get('enabled', True):
                m['enabled'] = False
                switched.append(m['id'])
    update_registry(change)
    report.setdefault('removed', []).append({'id': provider, 'routes_switched_off': len(switched)})
    log(f'removed provider {provider}: switched off {len(switched)} routes')


def run_wizard(grader=grade):
    """Test and add the models ticked in the console's provider wizard. Each
    request is recorded before its tests run, so a request is never paid for twice."""
    state = load_state()
    state.setdefault('wizard', {})
    waiting = [r for r in read_json(WIZARD, []) if isinstance(r, dict)
               and isinstance(r.get('id'), str) and state['wizard'].get(r['id']) != r.get('at')]
    if not waiting:
        return None
    today = date.today().isoformat()
    report, keys = new_report('wizard', today), provider_keys()
    report['skipped'] = []
    for request in waiting:
        state['wizard'][request['id']] = request.get('at')
        write_json(DATA / 'state.json', state)
        if request.get('op') == 'remove_provider':
            guarded(report, f"remove/{request.get('provider')}", lambda: remove_provider_routes(request, report))
            write_json(DATA / 'last-wizard.json', report)
            continue
        found = wizard_candidates(request, registry_models(), keys, report)
        write_json(DATA / 'last-wizard.json', report)
        for c in found:
            log(f"testing wizard model {c['provider']} {c['model']}")
            guarded(report, key_of(c), lambda: add_model(c, keys, report, grader, today))
            write_json(DATA / 'last-wizard.json', report)
    report['finished'] = int(time.time())
    write_json(DATA / 'last-wizard.json', report)
    return report


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    log(f'model keeper ready; daily run at {RUN_AT_UTC} UTC')
    while True:
        try:
            utc_now = time.gmtime()
            utc_today = time.strftime('%Y-%m-%d', utc_now)
            if time.strftime('%H:%M', utc_now) >= RUN_AT_UTC and \
                    load_state().get('last_daily_utc') != utc_today:
                run_daily()
                state = load_state()
                state['last_daily_utc'] = utc_today
                write_json(DATA / 'state.json', state)
            run_approvals()
            run_wizard()
        except Exception as error:
            log(f'run failed: {type(error).__name__}: {error}')
        write_json(DATA / 'heartbeat.json', {'at': int(time.time())})
        time.sleep(60)


if __name__ == '__main__':
    main()
