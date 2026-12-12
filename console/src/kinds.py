"""Shared by the console and the model keeper: what a listed model is for,
and the public price catalog. No router state, no secrets."""
import json
import urllib.request

CATALOG_NAMES={'cloudflare':'cloudflare-workers-ai','novita':'novita-ai','ollama':'ollama-cloud'}
KINDS=('chat','embedding','rerank','moderation','ocr','speech','image or video')
KIND_WORDS=(
    ('rerank',('rerank',)),
    ('embedding',('embed','/bge-','/e5-','gte-')),
    ('moderation',('moderation','guard','safety','-pii')),
    ('ocr',('ocr',)),
    ('speech',('tts','whisper','transcribe','speech','voxtral','orpheus','cosyvoice','audio','realtime')),
    ('image or video',('image','flux','diffusion','sdxl','dall-e','sora','veo-','imagen','video','wan2')),
)

def model_kind(ident,capabilities,card):
    """A sorting aid, not a verdict: provider flags first, then catalog, then the name."""
    if capabilities:
        if capabilities.get('completion_chat'):return 'chat'
        for flag,kind in (('embedding','embedding'),('moderation','moderation'),('classification','moderation'),('ocr','ocr'),('audio','speech'),('audio_speech','speech'),('audio_transcription','speech')):
            if capabilities.get(flag):return kind
    name='/'+ident.casefold()
    for kind,words in KIND_WORDS:
        if any(word in name for word in words):return kind
    output=card.get('modalities',{}).get('output',[])
    if output and 'text' not in output:
        return 'speech' if 'audio' in output else 'image or video'
    return 'chat'

def fetch_catalog():
    request=urllib.request.Request('https://models.dev/api.json',headers={'User-Agent':'SovereignRouter-Console/1.0'})
    with urllib.request.urlopen(request,timeout=20) as response:
        payload=response.read(32*1024*1024+1)
    if len(payload)>32*1024*1024:
        raise ValueError("Catalog too large")
    catalog=json.loads(payload)
    if not isinstance(catalog,dict):raise ValueError("Invalid catalog")
    return catalog

# Whole-test token estimate, used for the paid ceiling and the cost shown before approval.
TEST_INPUT_TOKENS,TEST_OUTPUT_TOKENS=90_000,8_000

def test_cost(price_in,price_out):
    return ((price_in or 0)*TEST_INPUT_TOKENS+(price_out or 0)*TEST_OUTPUT_TOKENS)/1e6
