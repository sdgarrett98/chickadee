"""Shared local inference transport. No hosted endpoints or automatic cloud fallback."""
import json, urllib.request


def chat(payload,timeout):
    payload=dict(payload)
    # Qwen reasoning consumes the structured response budget. Others retain their
    # native defaults because not all models support the think parameter.
    if payload['model'].startswith(('qwen3:', 'qwen3.5:', 'qwen3.6:')):
        payload['think']=False
    if 'cloud' in payload['model'].casefold() or '/' in payload['model'] and payload['model'].startswith('https:'):
        raise ValueError('Only local models are supported')
    req=urllib.request.Request('http://127.0.0.1:11434/api/chat',json.dumps(payload).encode(),{'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=timeout) as r:result=json.load(r)
    if result.get('done_reason')!='stop':raise ValueError('Incomplete model response')
    return json.loads(result['message']['content'])
