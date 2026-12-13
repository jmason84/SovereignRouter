import json,os,time,urllib.request as u,urllib.error as err,urllib.parse as url
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
class Direct(u.HTTPRedirectHandler):
    def redirect_request(self,*args):return None
registry=json.loads(Path(os.environ.get('KEEPER_REGISTRY', '/inventory/registry.json')).read_text())['models']
hosts={'aion':'api.aionlabs.ai','cerebras':'api.cerebras.ai','cloudflare':'api.cloudflare.com','deepseek':'api.deepseek.com','google':'generativelanguage.googleapis.com','huggingface':'router.huggingface.co','kilo':'ai-gateway.kilo.ai','meta':'api.meta.ai','mistral':'api.mistral.ai','novita':'api.novita.ai','nrouter':'api.nrouter.ai','nvidia':'integrate.api.nvidia.com','orcarouter':'api.orcarouter.ai','unorouter':'api.unorouter.com','zai':'api.z.ai','groq':'api.groq.com','deepinfra':'api.deepinfra.com','ollama':'ollama.com','openai':'api.openai.com','openrouter':'openrouter.ai','siliconflow':'api.siliconflow.com'}
defaults={'groq':'/openai/v1','openrouter':'/api/v1','deepinfra':'/v1/openai'}
def per_million(value):
    try:number=float(value)
    except (TypeError,ValueError):return None
    return round(number*1000000,6) if number>=0 else None
def details(m):
    pricing=m.get('pricing') if isinstance(m.get('pricing'),dict) else {}
    top=m.get('top_provider') if isinstance(m.get('top_provider'),dict) else {}
    context=m.get('context_length') or top.get('context_length') or m.get('max_context_length') or m.get('context_window')
    parameters=m.get('supported_parameters') or []
    output=(m.get('architecture') or {}).get('output_modalities') if isinstance(m.get('architecture'),dict) else None
    return {'input':per_million(pricing.get('prompt')),'output':per_million(pricing.get('completion')),
            'context':context if isinstance(context,int) and context>0 else None,
            'reasoning':'reasoning' in parameters,'modalities':output or []}
def run(p):
    result={'provider':p,'status':'pending','models':[]}
    try:
        entries=[m for m in registry if m['provider']==p]
        known={m['model'] for m in entries}
        base=next((m['base_url'] for m in entries if m.get('base_url')), 'https://'+hosts[p]+defaults.get(p,'/v1'))
        result['base']=base
        endpoint=base.rstrip('/')+'/models'
        if p=='google':endpoint='https://generativelanguage.googleapis.com/v1beta/openai/models'
        if p=='cloudflare':endpoint=base.split('/ai/')[0]+'/ai/models/search?per_page=100'
        parts=url.urlsplit(endpoint)
        if parts.scheme!='https' or parts.hostname!=hosts[p] or parts.username or parts.password or parts.port not in (None,443):raise ValueError()
        keypath=Path('/run/provider-keys')/(p+'.key')
        if not keypath.is_file():result['status']='No installed provider key';return result
        def fetch(auth):
            headers={'User-Agent':'SovereignRouter-Discovery/1.0','Accept':'application/json'}
            if auth:headers['Authorization']='Bearer '+keypath.read_text().strip()
            with u.build_opener(u.ProxyHandler({}),Direct).open(u.Request(endpoint,headers=headers),timeout=12) as resp:
                data=resp.read(12000001)
            if len(data)>12000000:raise ValueError()
            raw=json.loads(data)
            items=raw.get('data',raw.get('result',[]))
            if not isinstance(items,list):raise ValueError()
            return {m.get('id') if p!='cloudflare' else m.get('name') :m for m in items if isinstance(m,dict)}
        cards=fetch(True)
        try:anon=fetch(False)
        except err.HTTPError as e:
            if e.code in (401,403):anon={}
            else:anon=None
        except Exception:anon=None
        if not cards:result['status']='Empty or unsupported response';return result
        result['status']='Catalog returned'
        for ident,m in sorted(cards.items(),key=lambda pair:str(pair[0])):
            if not isinstance(ident,str) or not ident:continue
            aliases=m.get('aliases') or []
            configured=any(x in known for x in [ident]+[a for a in aliases if isinstance(a,str)])
            result['models'].append({'id':ident,'configured':configured,'enabled_for_review':False,'aliases':[a for a in aliases if isinstance(a,str)],'evidence':'Publicly listed' if anon is not None and ident in anon else 'Authenticated listing' if anon is not None else 'Listing; account scope unverified','capabilities':m.get('capabilities',{}) if p=='mistral' else {},**details(m)})
    except err.HTTPError as e:result['status']='HTTP '+str(e.code)
    except Exception as e:result['status']=type(e).__name__
    return result
first=run('mistral')
with ThreadPoolExecutor(max_workers=4) as pool:results=[first,*pool.map(run,sorted(set(hosts)-{'mistral'}))]
out=Path('/out/review.tmp')
out.write_text(json.dumps({'checked':int(time.time()),'providers':results}))
os.replace(out,'/out/review.json')
