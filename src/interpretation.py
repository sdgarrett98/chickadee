"""Small, bounded interpretation helpers; never access Apple or execute actions."""
import re

WEEKDAYS='monday|tuesday|wednesday|thursday|friday|saturday|sunday'
VERBS=r'(?:schedule|book|add|create|remind|mark|complete|cross off|check off|rename|reschedule|move|extend|shorten|cancel|delete|remove|list|show|put|set|make|change|postpone|push)'

def split_requests(text):
    # Only split explicit new commands, not compound titles such as paint and clean garage.
    return [p.strip(' ,;') for p in re.split(r'\s*(?:;|\n|,?\s+and\s+(?:then\s+)?|,?\s+then\s+|,\s*)(?='+VERBS+r'\b)',text,flags=re.I) if p.strip(' ,;')]

def delta_minutes(text):
    m=re.search(r'\b(?:by|another|extra|additional)\s+(?:(\d+|one|two|three|four|half(?: an?)?|a|an)\s+)?(hours?|hrs?|minutes?|mins?)\b',text,re.I)
    if not m: return None
    n=m[1] or 'one'; amount=int(n) if n.isdigit() else {'one':1,'two':2,'three':3,'four':4,'half':.5,'half an':.5,'half a':.5,'a':1,'an':1}[n.lower()]
    sign=-1 if re.search(r'\b(shorten|reduce|less|shorter|cut)\b',text,re.I) else 1
    return sign*int(amount*(60 if m[2].lower().startswith('h') else 1))

def recurrence(text):
    # Reject schedules that the existing native bridge cannot represent faithfully.
    if re.search(r'\b(?:every other|every \d+|weekdays|weekends|biweekly|fortnightly|twice|until|except)\b',text,re.I) and re.search(r'\b(?:every|repeat|recurring|weekly|daily|weekdays|weekends|biweekly|fortnightly|twice)\b',text,re.I):
        raise ValueError('That repeat pattern is not supported yet.')
    if re.search(r'\bevery\s+(?:'+WEEKDAYS+r')\s*(?:,|and|or)\s*(?:'+WEEKDAYS+r')\b',text,re.I): raise ValueError('Multiple repeat days are not supported yet.')
    for freq,pattern in [('weekly',r'\b(?:weekly|every week|each week|(?:every|each) (?:'+WEEKDAYS+r'))\b'),('daily',r'\b(?:daily|every day|each day)\b'),('monthly',r'\b(?:monthly|every month|each month)\b'),('yearly',r'\b(?:yearly|annually|every year|each year)\b')]:
        if re.search(pattern,text,re.I): return freq
    return None

def recurring_title(text):
    m=re.match(r'^\s*(?:schedule|book)\s+(.+?)\s+(?:every|each)\s+(?:'+WEEKDAYS+r'|day|week|month|year)\b',text,re.I)
    return m[1].strip() if m else None

def expected_action(text,context=None):
    t=text.strip().lower(); prev=(context or {}).get('last_successful_action',{})
    task=bool(re.search(r'\b(?:task|reminder|deadline|due date|project list|reminders|tasks)\b',t))
    event=bool(re.search(r'\b(?:event|calendar|appointment|meeting|dinner|lunch|haircut)\b',t))
    if re.match(r'^(?:actually|make it|give (?:us|me) another|extend it|move it|change it)\b',t) and prev.get('op') in ('create_event','update_event'): return 'update_event'
    if re.search(r'\b(?:due|deadline|due date)\b',t) and re.match(r'^(?:make|set|change|move|push|postpone|reschedule)\b',t): return 'reschedule_task'
    if re.match(r'^(?:rename|change the name of)\b',t) or (task and re.match(r'^call\b',t) and t.endswith('instead')): return 'rename_task'
    if re.match(r'^take\b',t) and re.search(r'\boff\s+(?:our |my |the )?(?:task list|reminders|project list)\b',t): return 'delete_task'
    if re.match(r'^(?:extend|shorten)\b',t) and not task: return 'update_event'
    if re.match(r'^(?:move|reschedule|push|postpone|change)\b',t):
        if task and not event: return 'reschedule_task'
        if event and not task: return 'update_event'
    return None

def conversational(text):
    t=' '.join(text.casefold().split()).rstrip('!.?')
    if t in ('thanks','thank you','thank you so much','great thanks','awesome thanks','perfect thanks'): return 'You’re welcome!'
    if t in ('hi','hey','hello','good morning','good evening','good afternoon'): return 'Hi! Need help with your calendar or household projects?'
    if t in ('help','what can you do','what can you help me with','how can you help'): return 'I can manage your calendar and household projects, check upcoming events, and undo supported changes. Just tell me what you need.'
    return None
