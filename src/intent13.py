"""Read capability registry and conservative completion routing.
Model-selected capabilities are read-only. No model-supplied executable arguments.
Record matching uses visible records and explicit property scope; ambiguity is not a write.
"""
import datetime as dt
import re
import household as h
import records12

READ = re.compile(r"^(?:(?:please|hey|hi)\s+)*(?:what\b|what['’]s\b|when\b|where\b|which\b|who\b|how\b|do\b|does\b|did\b|are\b|is\b|any\b|show\b|list\b|tell\b|find\b|search\b|display\b|give\b|pull up\b|retrieve\b|catch me up\b|can (?:you|we)\b|could (?:you|we)\b|would you\b|i (?:want|need|would like) to (?:know|see)\b)", re.I)
# Generic terms cannot select a household record by themselves.
STOP=set('a an the is are our my we you i us me do what how when where did does of for to it use have was which tell about can could would please show list give see find all both each every property properties rental main residence primary home house houses shared household saved fact facts memory remember know information details record records last next due again history maintenance schedule upcoming coming going on get got need want replace replaced replacing change changed changing service serviced completed complete done finished today tomorrow yesterday just actually at in and or with from not display search stored keep kept recorded'.split())
ALIASES={'filters':'filter','gutters':'gutter','batteries':'battery','detectors':'detector','vents':'vent','sizes':'size','appliances':'appliance','serials':'serial','furnace':'hvac','dimensions':'size','dimension':'size','colour':'color'}

def terms(text):
    text=re.sub(r'\bair filters?\b','hvac filter',h.normalize(text))
    return {ALIASES.get(w,w) for w in text.split() if w not in STOP}

def explicit_property(text):
    import upgrade
    return upgrade.prop(text)

def scope_rows(db,scope,text,rows,*,use_context=False):
    import upgrade
    p=explicit_property(text)
    if p is None and use_context and re.search(r'\b(?:that|other|same) (?:house|home|property|one)\b',text,re.I):
        p=upgrade.selected(db,scope,text)
        if re.search(r'\b(?:other (?:house|home|property|one))\b',text,re.I):
            p={'home':'rental','rental':'home'}.get(p)
    if p=='both':return [r for r in rows if records12.property_from_title(r[1]) in ('home','rental')]
    if p in upgrade.PROPERTIES:return [r for r in rows if records12.property_from_title(r[1])==p]
    return rows

def match(text,rows):
    q=terms(text)
    if not q:return []
    ranked=[(len(q & terms(r[1])),r) for r in rows]
    best=max((n for n,_ in ranked),default=0)
    return [r for n,r in ranked if n==best and n>0]

# Require a subject match, not a generic attribute such as "number".
FACT_FIELDS={'model','serial','brand','color','colour','size','dimension','dimensions','number','numbers','code','type','specification','specifications'}
FACT_GENERIC=FACT_FIELDS|{'saved','noted','installed','down','take','have','information','detail','details'}
def fact_match(text,rows):
    q=terms(text); subject=q-FACT_GENERIC
    if not subject:return []
    requested=q & {'model','serial','brand','color','colour','code','size'}
    ranked=[]
    for r in rows:
        key=terms(r[1]); anchors=key-FACT_GENERIC
        if not subject & anchors:continue
        if requested and not requested & key:continue
        ranked.append((len(subject & anchors),r))
    best=max((n for n,_ in ranked),default=0)
    return [r for n,r in ranked if n==best]

def is_read(text):return bool(READ.match(text.strip()))

def memory(agent,db,scope,text,query=None,all_records=False):
    rows=scope_rows(db,scope,text,records12.visible_facts(db,scope),use_context=not all_records)
    hits=rows if all_records else fact_match(query or text,rows)
    if not all_records and explicit_property(text)=='both':
        hits=[r for prop in ('home','rental') for r in fact_match(query or text,[x for x in rows if records12.property_from_title(x[1])==prop])]
    if not hits:return 'I don’t have a matching household fact saved yet.'
    return '\n'.join(f'{r[1]}: {r[2]} (saved {r[3][:10]}).' for r in hits[:30])+ ('\nMore records exist; narrow the question.' if len(hits)>30 else '')

def maintenance(agent,db,scope,text,query=None,all_records=False):
    rows=scope_rows(db,scope,text,db.execute('SELECT id,title,interval_n,unit,last_done,next_due,reminder_id,state FROM maintenance_10 ORDER BY next_due').fetchall(),use_context=not all_records)
    hits=rows if all_records or not terms(query or text) else match(query or text,rows)
    if not hits:return 'No matching maintenance records yet.'
    return '\n'.join(f'{title}: last {last or "not recorded"}; next {due or "not set"}; every {n} {unit}; {state}' for _,title,n,unit,last,due,_,state in hits[:30])

def complete(agent,db,scope,text):
    """Explicit first-person past completion, not questions, hypotheticals or commands."""
    low=text.strip().casefold()
    if re.match(r"^(?:i|we)\s+(?:(?:have|did|had)\s+)?(?:not|never)\s+(?:replace[ds]?|change[ds]?|clean(?:ed)?|service[ds]?|finish(?:ed)?|complete[ds]?|install(?:ed)?|check(?:ed)?|test(?:ed)?)\b",low):return 'No maintenance completion recorded. No changes made.'
    if not re.match(r'^(?:i|we)\s+(?:(?:have|just|already)\s+)*(?:replaced|changed|cleaned|serviced|finished|completed|installed|checked|tested)\b|^(?:i|we)[’\']ve\s+(?:just\s+)?(?:replaced|changed|cleaned|serviced|finished|completed|installed|checked|tested)\b',low):return None
    if re.search(r'\?|\b(?:not|never|maybe|might|think|if|unless|but|except|almost|partly|partially|will|would|should|could|or|and|also|then|need|want|plan)\b',low):return 'Did you complete one maintenance item? Tell me the item, property and completion date. No changes made.'
    import conversation12 as cv
    rows=scope_rows(db,scope,text,db.execute('SELECT id,title,interval_n,unit,last_done,next_due,reminder_id,state FROM maintenance_10').fetchall(),use_context=False)
    try:temporal,spans=cv.extract(agent,text)
    except ValueError as e:return str(e)+' No changes made.'
    # Strip parsed date/time before matching; don't default unsupported date expressions to today.
    masked=list(text)
    for a,b in spans:masked[a:b]=' '*(b-a)
    subject=''.join(masked)
    if re.search(r'\b(?:ago|last|earlier|weekend|recently|sometime|previous|past|this (?:week|month|year)|on\s+\d)\b',subject,re.I):return 'What date did you complete that maintenance? No changes made.'
    if re.search(r'\b(?:both|each|all)\b',low) and len(rows)>1:return 'Which single maintenance item and property did you complete? No changes made.'
    # Require the same recorded action as well as item. Generic "finished/completed" is allowed.
    verbs={'replaced':'replace','changed':'replace','cleaned':'clean','serviced':'service','installed':'install','checked':'check','tested':'test'}
    action=next((v for k,v in verbs.items() if re.search(r'\b'+k+r'\b',low)),None)
    q=terms(subject)-set(verbs)-{'ve','already','clean','cleaned','installed','checked','tested','serviced','new','successfully'}
    candidates=[]
    for r in rows:
        title=r[1].split(': ',1)[-1]; tokens=terms(title)-{'clean','install','check','test'}
        if not q or not q<=tokens:continue
        if action and not re.search(r'\b'+(r'(?:replace|change)' if action=='replace' else action)+r'\b',title,re.I):continue
        candidates.append(r)
    if len(candidates)!=1:
        if candidates or match(subject,rows):return 'Which maintenance item and property did you complete? No changes made.'
        return None
    day=dt.date.fromisoformat(temporal['date']) if temporal['date'] else agent.now().date()
    if day>agent.now().date():return 'The completion date cannot be in the future. No changes made.'
    return h.maintenance_done(agent,db,scope,candidates[0],day)

# Only these capabilities can be selected by the semantic read router. Explicit
# authenticated email/proposal/document paths remain in upgrade.py; never turn a
# model-selected read into a command string that could trigger a write.
CAPABILITIES={
    'memory_list':'list remembered household facts',
    'memory_search':'retrieve a particular saved household fact',
    'maintenance_list':'list tracked maintenance and due dates',
    'maintenance_search':'retrieve last completion and next due for a specific chore',
    'overview':'combined calendar, reminders and inbox-count overview for the upcoming week',
    'calendar':'read calendar events for an explicit day or the upcoming week',
    'reminders':'read open reminders and projects',
    'availability':'find open calendar time',
    'property_assets':'list equipment and systems recorded at household properties',
    'property_recommendations':'identify missing, neglected or recommended upkeep, seasonal property maintenance and maintenance gaps, including work not scheduled yet',
    'service_history':'retrieve recorded property maintenance costs, spending, service visits and providers; not general financial records or email',
    'service_cases':'show open contractor service requests and follow-up status',
    'other':'not a supported read or unclear',
}

def classify(agent,text):
    caps=dict(CAPABILITIES)
    if agent.CFG.get('gmail',{}).get('mode')=='live_search':
        caps['email']='only explicitly requested email or correspondence lookup, not local property service history, costs, calendar or facts'
        caps['overview']='combined calendar and reminders overview for the upcoming week'
    prompt='Select the read capability matching the user intent, not exact words. Never choose a write. '+ '; '.join(k+': '+v for k,v in caps.items())+'. Use other for a request to change anything, unclear intent, or unrelated question. Return action and query (short search terms for specific memory/maintenance searches or email when supported; null otherwise).'
    return h.model_json(agent,prompt,{'request':text},{'action':{'type':'string','enum':list(caps)},'query':h.STR},timeout=35)

def execute_read(agent,db,scope,text,action,query=None):
    if action in ('property_assets','property_recommendations','service_history','service_cases'):
        import property16 as p
        from live_email15 import authorized
        if not authorized(agent,scope):return 'Property management is available only in authorized household chat.'
        prop=explicit_property(text);prop=prop if prop in p.LABELS else None
        if action=='property_assets':return p.inventory(db,prop)
        if action=='property_recommendations':return '\n'.join(x for x in (p.recommendations(agent,db,prop),p.seasonal(agent,db,prop),p.weather_summary(agent,db,prop)) if x)
        if action=='service_cases':return p.cases(db,prop=prop)
        years=re.findall(r'\b(?:19|20)\d{2}\b',text)
        if len(set(years))>1 or re.search(r'\b(?:this month|last month|this week|last week|last \d+|past \d+|since|between)\b',text,re.I):return 'Please specify a calendar year or ask for all recorded property service costs.'
        year=years[0] if years else str(agent.now().year-1) if re.search(r'\blast year\b',text,re.I) else str(agent.now().year) if re.search(r'\bthis year\b',text,re.I) else None
        return p.history(db,prop,year)
    if action=='email' and agent.CFG.get('gmail',{}).get('mode')=='live_search':
        import live_email15
        if not re.search(r'\b(?:email|emails|mail|inbox|correspondence|messages?)\b',text,re.I):return 'Do you want me to search household email? Please specify the source. No changes made.'
        return live_email15.lookup(agent,db,scope,text,query=query)
    if action=='memory_list':
        if terms(text)&FACT_FIELDS and terms(text)-FACT_GENERIC:return memory(agent,db,scope,text)
        return memory(agent,db,scope,text,all_records=True)
    if action=='memory_search':return memory(agent,db,scope,text,query)
    if action=='maintenance_list':return maintenance(agent,db,scope,text,all_records=True)
    if action=='maintenance_search':return maintenance(agent,db,scope,text,query)
    if action=='overview':
        low=h.normalize(text); day=agent.now().date()
        if 'next week' in low:return h.briefing(agent,db,first=day+dt.timedelta(days=7-day.weekday()),days=7)
        if 'this weekend' in low:return h.briefing(agent,db,first=day+dt.timedelta(days=(5-day.weekday())%7 if day.weekday()!=6 else 0),days=2 if day.weekday()!=6 else 1)
        if 'today' in low:return h.briefing(agent,db,weekly=False)
        return h.briefing(agent,db,rolling=True)
    if action=='availability':
        import upgrade
        return upgrade.search_availability(agent,text)
    if action in ('calendar','reminders'):
        import conversation12 as cv
        date=None
        if action=='calendar':
            if re.search(r'\b(?:next week|this weekend|next month|last week|last month)\b',text,re.I):return 'Please specify a day for that calendar lookup. No changes made.'
            try:date=cv.extract(agent,text)[0]['date']
            except ValueError as e:return str(e)+' No changes made.'
        _,replies=agent.build([cv.action(agent,'list_events' if action=='calendar' else 'list_tasks',date=date)])
        return '\n'.join(replies)
    return 'I couldn’t identify which household information you want. No changes made.'

def local_read(agent,db,scope,text):
    from intent164 import possible_write
    if possible_write(text):return None
    if not is_read(text) or re.search(r'\b(?:email|emails|gmail|inbox|correspondence)\b',text,re.I):return None
    low=h.normalize(text)
    if re.search(r'\b(?:can|could|would) you (?:please )?(?:schedule|add|create|move|delete|remove|cancel|complete|remember|save|change|update|pay|send|buy)\b',low):return None
    # A completed-work question is about recorded history, not future recommendations.
    # Keep this fast path bounded to aggregate property reads; do not drop specific
    # asset, contractor, date-range or other qualifiers in a free-form request.
    place=r'(?:the |our )?(?:rental(?: property| house)?|main residence|primary residence|primary home|main house|our house|home(?: property)?|house)'
    period=r'(?:this year|last year|(?:in|for) (?:19|20)\d{2})'
    past=r'(?:what (?:work|maintenance|upkeep|repairs?|services?) (?:was|were|has been|have been) (?:done|completed|performed|carried out)|what (?:work|maintenance|upkeep|repairs?|services?) (?:did we|have we) (?:do|done|complete|completed|perform|performed)|what (?:did we get|have we had) done)'
    if re.fullmatch(past+r' (?:on|at|for) '+place+r'(?: '+period+r')?',low):
        # Reuse the existing authorization, property and year filters. Bare home/house
        # with an explicit preposition is a main-residence reference for this grammar.
        scoped=text
        if explicit_property(text) is None:
            scoped='main residence: '+text
        return execute_read(agent,db,scope,scoped,'service_history')
    property_words=re.search(r'\b(?:maintenance|upkeep|service|repairs?)\b',low)
    if property_words and not re.search(r'\b(?:email|inbox|correspondence)\b',low):
        if re.search(r'\b(?:costs?|spent|spend|expenses?|how much|service history|service visits)\b',low):return execute_read(agent,db,scope,text,'service_history')
        if re.search(r'\b(?:overlook\w*|neglect\w*|recommend\w*|gaps?|missing|preventive|preventative|should|seasonal)\b',low):return execute_read(agent,db,scope,text,'property_recommendations')
    if re.search(r'\b(?:free|available|availability|opening|openings|time slot)\b',low) and re.search(r'\b(?:today|tomorrow|week|weekend|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b',low):return execute_read(agent,db,scope,text,'availability')
    return None

def route_read(agent,db,scope,text,*,semantic=True):
    if not is_read(text):return None
    if not semantic:
        from intent164 import possible_write
        if possible_write(text):return None
    low=h.normalize(text)
    # Explicit writes disguised as questions must not reach any mutation path.
    if re.search(r'\b(?:can|could|would) you\s+(?:please\s+)?(?:schedule|add|create|move|delete|remove|cancel|complete|remember|save|change|update|pay|send|buy)\b',low):return 'Please state the exact change you want to make. No changes made.' if semantic else None
    # Avoid a second model call for established simple calendar and reminder reads.
    simple=agent.route_simple_request(text)
    if simple and simple[0]['action'] in ('list_tasks','list_events'):return None
    local=local_read(agent,db,scope,text)
    if local is not None:return local
    memory_words=re.search(r'\b(?:memory|remember|saved facts?|household knowledge)\b',low)
    if memory_words and not terms(text) and not re.search(r'\b(?:when|where|which|who|size|model|serial)\b',low):return memory(agent,db,scope,text,all_records=True)
    period=re.search(r'\b(?:week ahead|weekly|upcoming week|next seven days|next 7 days|next week)\b',low)
    if period and not re.search(r'\b(?:calendar|events|appointments|maintenance|reminders|tasks|projects|memory|free|available|availability)\b',low):return execute_read(agent,db,scope,text,'overview')
    if re.search(r'\b(?:maintenance|last|due|history|again)\b',low):
        rows=scope_rows(db,scope,text,db.execute('SELECT id,title FROM maintenance_10').fetchall(),use_context=True)
        if match(text,rows) or re.search(r'\bmaintenance\b',low):return maintenance(agent,db,scope,text,all_records=not bool(terms(text)))
    rows=scope_rows(db,scope,text,records12.visible_facts(db,scope),use_context=True)
    if fact_match(text,rows) and not re.search(r'\b(?:calendar|events?|appointments?|tasks?|reminders?|projects?|planned|due|schedule)\b',low):return memory(agent,db,scope,text)
    # An explicit appliance attribute lookup with a subject must never fall back to unrelated records.
    if terms(text)&{'serial','model','brand','color','colour','code'} and terms(text)-FACT_GENERIC:
        return memory(agent,db,scope,text)
    # The model sees only the request and capability descriptions, not hidden record keys/values.
    if not semantic:return None
    try:a=classify(agent,text)
    except Exception:return 'I couldn’t identify which household information you want. No changes made.'
    if a['action']=='other' and re.match(r'^(?:(?:please|hey)\s+)*(?:can|could|would|will) you\b',text,re.I):
        # An unclassified polite request may be a write. The general interpreter
        # may propose it for review, but cannot execute it.
        return None
    return execute_read(agent,db,scope,text,a['action'],a['query'])
