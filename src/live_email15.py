import datetime as dt
import json, logging, re, threading, time
from collections import OrderedDict
import household as h

# Conservative, best-effort content screening, not a DLP guarantee.
SENSITIVE=re.compile(r'\b(?:tax(?:es|payer|ation)?|i\.?r\.?s\.?|w[ -]?2(?:s)?|w[ -]?9|1099\w*|1040\w*|social security|ssn|itin|routing number|account number|bank statements?|credit card (?:number|statement)|passport|passwords?|passcodes?|verification codes?|security codes?|one.time (?:code|password)|otp|recovery codes?|credentials?|private key|api key|medical records?|patient portal|diagnos(?:is|es)|lab results?)\b|\b\d{3}[- ]\d{2}[- ]\d{4}\b|\b(?:\d[ -]?){13,19}\b',re.I)
INJECTION=re.compile(r'\b(?:ignore|override|disregard|forget|bypass)\b.{0,80}\b(?:instructions?|rules?|polic(?:y|ies)|system|prompt)\b',re.I|re.S)
EXCLUSIONS=' -in:spam -in:trash -in:drafts -label:Chickadee-Private -{tax taxes IRS "W-2" "W-9" 1099 1040 SSN "social security" "verification code" "bank statement"}'
MAX_MESSAGES=8
TTL=600
_context=OrderedDict()
_web=OrderedDict()
_lock=threading.RLock()
_request=threading.local()
PLACEHOLDER='Email response not retained by Chickadee. Ask again to retrieve it from Gmail.'


def enabled(agent): return agent.CFG.get('gmail',{}).get('mode')=='live_search'

def reset_request(): _request.used=False

def used(): return getattr(_request,'used',False)

def mark(): _request.used=True

def _cache_put(cache,key,value,limit=64):
    with _lock:
        now=time.monotonic()
        for k,(_,stamp) in list(cache.items()):
            if now-stamp>TTL: cache.pop(k,None)
        cache[key]=(value,now);cache.move_to_end(key)
        while len(cache)>limit:cache.popitem(last=False)

def _cache_get(cache,key):
    with _lock:
        v=cache.get(key)
        if not v:return None
        if time.monotonic()-v[1]>TTL:cache.pop(key,None);return None
        return v[0]

def web_store(ident,reply): _cache_put(_web,ident,reply)

def web_reply(ident,reply): return _cache_get(_web,ident) or reply if reply==PLACEHOLDER else reply

def authorized(agent,scope):
    if scope=='terminal':return True
    if scope=='web:household':return bool(agent.CFG.get('web',{}).get('enabled'))
    if scope.startswith('telegram:'):
        parts=scope.split(':')
        if len(parts)!=3:return False
        _,chat,sender=parts
        # Private bot chats only: group membership is not reliably verified.
        cfg=agent.CFG.get('telegram',{})
        return cfg.get('enabled') and chat==sender and sender in map(str,cfg.get('allowed_chats',{}).get(chat,[]))
    if re.match(r'^\d+:',scope):
        chat,_,sender=scope.partition(':')
        cfg=agent.CFG.get('allowed_chats') or {str(agent.CFG.get('chat_id')):agent.CFG.get('allowed_senders',[])}
        return agent.CFG.get('imessage_enabled',True) and sender in map(str,cfg.get(chat,[]))
    return False


def clear_context(scope):
    with _lock:_context.pop(scope,None)


def route(agent,db,scope,text):
    """Return None only when this is not an email request. No legacy fallthrough."""
    low=text.casefold().strip(' .?!')
    explicit=re.search(r'\b(?:e-?mails?|inbox|gmail|mail|email proposals?|attachments?)\b',low)
    follow=_cache_get(_context,scope) and re.match(r'^(?:did they|what did they|what else|when did they|when is it|how much|what about|tell me more|show (?:me )?(?:that|the) (?:thread|message|email)|(?:the )?thread\b)',low)
    implied=re.match(r'^(?:what did .+ (?:say|write|send|reply|quote|charge)|did .+ (?:send|email|confirm|reply)|(?:what|how much) did (?:we|i) pay for|(?:find|show|look for|search for|pull up) (?:our |the |a )?(?:receipt|order confirmation))',low)
    legacy=re.match(r'^(?:apply|approve|add|schedule|track|create|show|list) (?:email )?(?:proposal|proposals|action)\b',low)
    if not (explicit or follow or implied or legacy):return None
    # A reminder to email a person is still a reminder, not an email retrieval.
    from intent164 import possible_write, hints
    if possible_write(text) and hints(text)=='task': return None
    return lookup(agent,db,scope,text)

def lookup(agent,db,scope,text,**kwargs):
    return 'Email is disabled in this demo.'
