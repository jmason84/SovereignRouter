import concurrent.futures
from decimal import Decimal
import httpx
import json
import os
from pathlib import Path
import time

ROUTES = {
    'Solar': ('openrouter/solar-mini-4-5', 'openrouter', 'upstage/solar-mini-4-5'),
    'Ling': ('openrouter/ling-3.0-flash', 'openrouter', 'inclusionai/ling-3.0-flash'),
    'NeMo': ('deepinfra/mistral-nemo-instruct-2407', 'deepinfra', 'mistralai/Mistral-Nemo-Instruct-2407'),
    'GLM': ('openrouter/glm-flash-latest', 'openrouter', '~z-ai/glm-flash-latest'),
    'Qwen': ('siliconflow/qwen2.5-7b-instruct', 'siliconflow', 'Qwen/Qwen2.5-7B-Instruct'),
}
BASE = {'openrouter': 'https://openrouter.ai/api/v1',
        'deepinfra': 'https://api.deepinfra.com/v1/openai',
        'siliconflow': 'https://api.siliconflow.com/v1'}
RATES = {'openrouter': ('.25', '.75'), 'deepinfra': ('.029', '.03'), 'siliconflow': ('.05', '.05')}
CAP = Decimal('.03')
INPUT_RESERVE = 4096
OUTPUT_MAX = 512
TOOL_ARGS = {'sku': 'NOVA-17', 'warehouse': 'DEN-2', 'minimum_units': 12}
TOOL = {
    'type': 'function',
    'function': {
        'name': 'check_inventory',
        'description': 'Check stock at a warehouse before confirming availability.',
        'parameters': {'type': 'object', 'properties': {
            'sku': {'type': 'string'}, 'warehouse': {'type': 'string'},
            'minimum_units': {'type': 'integer'}},
            'required': list(TOOL_ARGS), 'additionalProperties': False},
    },
}
CASES = {
    'stock': ('Start with 80 units. Posted: order A ships 25, receipt B adds 16, '
              'a duplicate of receipt B adds 16, order E ships 13. Pending receipt C adds 10. '
              'Canceled order D would ship 5. Count each posted event ID once; ignore pending and canceled. '
              'Reorder strictly below 60. Reply with only one raw JSON object with keys on_hand (integer), '
              'reorder (boolean), ignored_ids (array of ignored pending/canceled IDs sorted ascending), '
              'and duplicate_id (string).',
              {'on_hand': 58, 'reorder': True, 'ignored_ids': ['C', 'D'], 'duplicate_id': 'B'}),
    'queue': ('A technician is free at 13:00 and can finish one task by 13:30. '
              'A priority 5, 20 minutes, requires a part arriving 13:15. '
              'B priority 4, 25 minutes, no prerequisites. C priority 4, 20 minutes, '
              'no prerequisites. D priority 5, 35 minutes, no prerequisites. '
              'Select highest priority among tasks that can finish by 13:30, with shorter duration winning ties. '
              'Reply with only one raw JSON object with keys selected (string), finish (HH:MM), '
              'eligible (array of eligible IDs sorted ascending), and infeasible_priority5 (array sorted ascending).',
              {'selected': 'C', 'finish': '13:20', 'eligible': ['B', 'C'], 'infeasible_priority5': ['A', 'D']}),
    'tool': ('Check whether warehouse DEN-2 has at least 12 units of SKU NOVA-17. '
             'Use the inventory tool before confirming availability. Do not invent stock levels.', TOOL_ARGS),
}
registry = {r['id']: r for r in json.loads(Path('/registry/registry.json').read_text())['models']}
for route_id, provider, model in ROUTES.values():
    row = registry[route_id]
    assert row['enabled'] and row['public_data_only'] and row['lane'] == 'paid'
    assert (row['provider'], row['model']) == (provider, model)
    assert row.get('base_url') in (None, BASE[provider])
    assert not row.get('extra_body')
keys = {provider: (Path('/app/state/keys') / f'{provider}.key').read_text().strip() for provider in BASE}
assert all(keys.values())
def reservation(provider):
    rate_in, rate_out = map(Decimal, RATES[provider])
    request_fee = Decimal('.001') if provider == 'openrouter' else Decimal(0)
    return (rate_in * INPUT_RESERVE + rate_out * OUTPUT_MAX) / 1_000_000 + request_fee

reserved = sum(reservation(p) * len(CASES) for _, p, _ in ROUTES.values())
assert reserved <= CAP
print(json.dumps({'cap': str(CAP), 'reserved': str(reserved), 'requests': 15}), flush=True)

def cost_record(provider, obj, usage):
    inference = obj.get('inference_status') or {}
    for label, value in (
        ('reported', usage.get('cost')),
        ('reported', usage.get('total_cost')),
        ('provider_estimate', usage.get('estimated_cost')),
        ('provider_estimate', inference.get('cost')),
        ('provider_estimate', inference.get('estimated_cost')),
    ):
        if isinstance(value, (int, float, str)) and not isinstance(value, bool):
            number = Decimal(str(value))
            if number.is_finite() and number >= 0:
                return str(number), label
    if provider != 'openrouter' and all(isinstance(usage.get(k), int) for k in ('prompt_tokens', 'completion_tokens')):
        a, b = map(Decimal, RATES[provider])
        return str((a * usage['prompt_tokens'] + b * usage['completion_tokens']) / 1_000_000), 'token_estimate'
    return None, 'unreported'

def run_route(item):
    name, (_, provider, model) = item
    results = []
    with httpx.Client(timeout=18, follow_redirects=False, trust_env=False,
                      transport=httpx.HTTPTransport(retries=0)) as client:
        for case, (prompt, expected) in CASES.items():
            request = {'model': model, 'messages': [{'role': 'user', 'content': prompt}],
                       'max_tokens': OUTPUT_MAX, 'stream': False, 'temperature': 0}
            if case == 'tool':
                request.update(tools=[TOOL], tool_choice='auto')
            if provider == 'openrouter':
                request['provider'] = {'allow_fallbacks': False, 'require_parameters': True,
                                       'max_price': {'prompt': .25, 'completion': .75, 'request': .001}}
            assert len(json.dumps(request['messages']) + json.dumps(request.get('tools', []))) < INPUT_RESERVE
            start = time.monotonic()
            result = {'route': name, 'case': case, 'score': 0, 'possible': 1 if case == 'tool' else 4}
            try:
                response = client.post(BASE[provider] + '/chat/completions', json=request,
                                       headers={'Authorization': f'Bearer {keys[provider]}'})
                result.update(ms=round((time.monotonic() - start)*1000), status=response.status_code)
                data = response.json()
                usage = data.get('usage') or {}
                result['cost'], result['cost_source'] = cost_record(provider, data, usage)
                result.update(input=usage.get('prompt_tokens'), output=usage.get('completion_tokens'),
                              model=data.get('model'), upstream=data.get('provider'))
                if response.is_success and data.get('choices'):
                    choice = data['choices'][0]
                    message = choice.get('message') or {}
                    result['finish'] = choice.get('finish_reason')
                    if case == 'tool':
                        calls = message.get('tool_calls') or []
                        function = calls[0]['function'] if len(calls) == 1 else {}
                        arguments = json.loads(function.get('arguments') or '{}')
                        result['score'] = int(function.get('name') == TOOL['function']['name']
                                              and arguments == expected)
                        result['detail'] = {'name': function.get('name'), 'arguments': arguments}
                    else:
                        received = json.loads(message.get('content') or '')
                        result['detail'] = received
                        if isinstance(received, dict) and received.keys() == expected.keys():
                            result['score'] = sum(type(received[key]) is type(value) and received[key] == value
                                                  for key, value in expected.items())
                else:
                    error = data.get('error') or {}
                    result['error_code'] = error.get('code') if isinstance(error, dict) else None
                    result['error_message'] = str(error.get('message', ''))[:180] if isinstance(error, dict) else ''
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
                result.update(ms=round((time.monotonic() - start)*1000), failure=type(exc).__name__)
            results.append(result)
    return results

with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
    for rows in pool.map(run_route, ROUTES.items()):
        for row in rows:
            print(json.dumps(row, ensure_ascii=True), flush=True)
