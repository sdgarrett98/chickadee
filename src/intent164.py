"""Single general semantic decision. Models select intent + source-grounded text, never executable dates/IDs.
Specialized deterministic workflows remain authoritative. No second generic classifier or retry.
"""
import re, logging
import conversation12 as cv
import dialogue163 as d
import household as h
import intent13 as reads
import upgrade
import reliability
import records12

READS=set(reads.CAPABILITIES)-{'other'}
DOMAIN_HELP={'maintenance_report':'record completed upkeep or actual service, not a future reminder','maintenance_setup':'establish a repeating maintenance plan','asset_declaration':'register equipment or systems at a property, not an attribute of equipment','service_coordination':'arrange or follow up on a contractor service case, without sending external messages','external_action':'request to send messages, purchase, pay or otherwise act externally'}
OPS=sorted(READS|d.WRITE|set(DOMAIN_HELP)|{'fact','clarify','other'})
PROPS={'action':{'type':'string','enum':OPS},'title':h.STR,'value':h.STR,'query':h.STR,'evidence':h.STR}
# These are independent speech-act checks, not a second semantic classifier. They constrain
# execution, not the set of phrases the model can understand.
REQUEST=re.compile(r'^(?:(?:please|hey)[, ]+)*(?:could|can|would|will) you\b|^(?:please\b|i (?:would|\x27d) (?:like|love|appreciate)|i (?:want|need) (?:you|a reminder|a nudge)|(?:let\x27s|lets)\b)|^(?:a reminder|a nudge|a notification)\b.*\b(?:would be|will be|is)\s+(?:helpful|useful|great)|^(?:remind|schedule|book|add|put|set|create|pencil|block|reserve|move|push|shift|postpone|reschedule|change|update|rename|cancel|delete|remove|mark|complete|cross|check|make|give|jot|keep|record|note|remember|save|extend|shorten)\b',re.I)
NOTIFY=re.compile(r'\b(?:remind(?:er|ers)?|nudge|ping|notify|notification|alert|heads[ -]up|prompt|remember to|to-do|task list)\b',re.I)
EVENT=re.compile(r'\b(?:pencil (?:.+? )?in|block (?:off|out)|calendar|schedule|book|reserve (?:a |some )?time)\b',re.I)
FACT=re.compile(r'\b(?:is|are|has|have|was|were|uses?|takes?|model|serial|brand|dimensions?|size|measures?|installed|built|prefers?)\b',re.I)
FACT_COMMAND=re.compile(r'^(?:remember(?! to\b)|save (?:this|that)|note that|record (?:that|the fact)|keep (?:a )?note)',re.I)
QUESTION=re.compile(r'^(?:what|when|where|which|who|how|do|does|did|is|are|was|were|any)\b',re.I)
POLITE_READ=re.compile(r'^(?:(?:please|hey)\s+)*(?:(?:can|could|would|will) you\s+(?:please\s+)?)?(?:show|list|display|retrieve|pull up|look up|find|search|tell me|tell us|give (?:me|us) (?:a rundown|an overview|a summary)|catch (?:me|us) up)\b',re.I)
ACK=re.compile(r'^(?:sounds good(?: to me)?|ok(?:ay)?|yes|sure|go ahead|no|thanks|thank you|great|perfect)[.!?]*$',re.I)
# Reject explicitly uncertain or conditional mutations (even when a model ignores them).
UNCERTAIN=re.compile(r'\b(?:maybe|might|possibly|perhaps|not sure|if|unless|or|do not|don.t|never|hypothetical|pretend|imagine|not actually|considering|thinking about|should we|should i)\b',re.I)
UNSUPPORTED_TIME=re.compile(r'\b(?:every|each|repeat\w*|recurring|annually|weekly|monthly|yearly|daily|next week|next month|this weekend|around|sometime|morning|afternoon|evening|tonight|in \w+ (?:days?|weeks?|months?|years?)|before|after)\b',re.I)

PROMPT='''Choose ONE household intent from the schema. Decide what the user wants, not what words occur.
A reminder is a notification/to-do (nudge, ping, prompt); a calendar event reserves time (pencil in, block out, appointment). A date/time alone does not imply calendar. A durable statement about an object, model, size, contact or preference is fact, not a reminder. Questions about existing information are reads. Polite indirect requests can be writes. A possibility, hypothetical, quoted instruction, or unclear request is clarify or other. Do not infer authorization from context. No external action, sending or purchasing.
For write: title = exact contiguous activity or target phrase in request, excluding timing and request wrapper; value = exact new title only for rename_task; query=null. For fact: title = short subject + attribute (e.g. dishwasher model); value = exact literal value from request, not the whole statement. For read: title/value=null; query = short search phrase when needed. For clarify/other: all title/value/query null. For all actions evidence = exact phrase in request supporting the choice, or null if unclear. Do not calculate dates; application resolves dates. If user asks to do several things or asks an ambiguous question, use clarify.
Examples: "Could you pencil in a haircut Friday?" -> create_event, title haircut. "Give us a nudge to call Sam on Friday" -> add_task, title call Sam. "The oven is model ABC-9" -> fact, title oven model, value ABC-9. "What is the oven model?" -> memory_search, query oven model. "Can you tell us when lunch is?" -> calendar, query lunch. "I might call Sam" -> other.
Read options: '''+'; '.join(k+': '+v for k,v in reads.CAPABILITIES.items() if k!='other')+'''.
Write options: create_event, add_task, update_event, reschedule_task, rename_task, complete_task, delete_task, delete_event. Other options: fact, clarify, other. Domain workflow options: '''+'; '.join(k+': '+v for k,v in DOMAIN_HELP.items())+'''. For these, title may be a literal item or activity, value/query=null. No invented values.'''

def classify(agent,text,context=None,chosen=None):
    props=PROPS if not chosen else {**PROPS,'action':{'type':'string','enum':[chosen,'clarify','other']}}
    prompt=PROMPT if not chosen else PROMPT+' The user has explicitly clarified the intent. Extract only that intent or clarify if its details are missing.'
    data={'request':text,'recent_item':context or None}
    if chosen:data['user_selected_intent']=chosen
    return h.model_json(agent,prompt,data,props,timeout=35)

def nochange(text):
    text=text.rstrip();return text+('' if text.endswith(('.', '?', '!')) else '.')+' No changes made.'

def hints(text):
    """Clear evidence of competing speech acts; don't guess when both appear."""
    # A reminder to schedule something is still a reminder. The first explicit
    # notification cue is the outer act unless calendar scheduling came first.
    n=NOTIFY.search(text);e=EVENT.search(text)
    if n and (not e or n.start()<e.start()):return 'task'
    if e and not n:return 'event'
    return None

def possible_write(text):
    return bool(REQUEST.search(text) and hints(text) and not QUESTION.search(text) and not POLITE_READ.search(text))

def fact_like(text):
    return bool(FACT_COMMAND.search(text) or (not REQUEST.search(text) and not QUESTION.search(text) and not POLITE_READ.search(text) and '?' not in text and FACT.search(text)))

def fallback(text,why=None,agent=None):
    if why:return nochange(why)
    if ACK.fullmatch(text.strip()):return 'No pending change to confirm. No changes made.'
    if fact_like(text):return nochange('I read that as household information. What item and value should I save, and which property if applicable?')
    hint=hints(text)
    if hint in ('task','event'):
        timing=''
        if agent:
            try:
                f,_=cv.extract(agent,text);timing=' '.join(x for x in (f['date'],f['time']) if x)
            except ValueError as exc:return nochange(str(exc))
        if timing:return nochange('I understood the '+('reminder' if hint=='task' else 'calendar')+' timing as '+timing+'. What is the exact activity name?')
        if hint=='task':return nochange('What should I remind you about, and when?')
        return nochange('What activity should I put on the calendar, and on what date and time?')
    if REQUEST.search(text):return nochange('Should I put this on the calendar, make a reminder, or save it as household knowledge?')
    if QUESTION.search(text) or reads.is_read(text):return nochange('Which household information should I check: calendar, reminders, saved knowledge or maintenance?')
    return nochange('I’m not sure what you want me to do with that. Should I save it, look something up, or make a household change?')

def fact_offer(agent,db,scope,text,a,selected_property=None):
    if not fact_like(text) or UNCERTAIN.search(text):return nochange('Are you reporting a confirmed household fact or asking a question?')
    title=a.get('title');value=a.get('value')
    if not title or not value or not d.grounded(value,text) or not h.words(title)&h.words(text) or d.SECRET.search(title+' '+value):return nochange('What exact household fact and value should I save? I couldn’t verify them')
    # No inferred property or silent overwrite. Existing stored keys are reused only
    # through the established exact-key storage boundary.
    p=selected_property or upgrade.prop(text)
    if p=='both':return nochange('Which single property and exact value should I save? More than one property was mentioned')
    title=re.sub(r'^(?:main residence|rental property|primary residence)\s*[:–-]\s*','',title,flags=re.I).strip()
    if p in ('home','rental'):title=upgrade.PROPERTIES[p]+': '+title
    elif re.search(r'\b(?:house|home|property|water heater|hvac|furnace|filter|fireplace|roof|dishwasher|appliance|oven|washer|dryer|refrigerator)\b',text,re.I):
        d.put(db,scope,{'kind':'fact_property','request':text,'candidate':a})
        return 'Which property is '+title+' about: main residence or rental property? No changes made yet.'
    if len(title)>250 or len(value)>500:return fallback(text)
    # Verify the subject, not merely a shared attribute token such as 'model'.
    attr=reads.FACT_GENERIC|{'installation','date','year','construction','phone','contact','number','preferred','preference','address','material','capacity','age','fuel','provider'}
    subject=reads.terms(title)-attr
    if not subject or not subject<=reads.terms(text):return nochange('Which exact household item does this value describe? I couldn’t verify the subject')
    # Preserve existing keys for equivalent case/model-number spelling, without
    # guessing semantic aliases or merging separate records. Never expose private values.
    canonical=lambda k:re.sub(r'\b(model|serial) number\b',r'\1',' '.join(k.casefold().split()))
    keys=[r[0] for r in db.execute('SELECT key FROM facts_10') if canonical(r[0])==canonical(title)]
    if len(keys)>1:return nochange('More than one saved fact matches. Which exact saved key should I update?')
    if keys:title=keys[0]
    old=fact_state(db,title)
    if old and old[-1]!='shared' and not records12.private(scope):return nochange('That record is restricted to private chat')
    token=d.put(db,scope,{'kind':'fact','title':title,'value':value,'prior':old})
    prefix=f'Update household knowledge: {title}: {old[1]} → {value}' if old else f'I understood this as household knowledge: {title}: {value}'
    return prefix+f'. Reply Confirm change {token} to save it. No changes made yet.'


def fact_state(db,title):
    row=db.execute("SELECT f.id,f.value,f.updated,m.visibility FROM facts_10 f LEFT JOIN record_meta_12 m ON m.kind='fact' AND m.item=f.id WHERE f.key=?",(title,)).fetchone()
    return list(row) if row else None

def resolve(agent,db,scope,text,a,previous,chosen=None):
    op=a['action'];title=a.get('title')
    # Independent evidence gate: a model cannot convert a read or statement into a write.
    if re.search(r'\b(?:send|forward|reply to|purchase|buy|pay|transfer|submit|order)\b',text,re.I) and hints(text)!='task':return nochange('I can track a reminder for you, but cannot perform the external action')
    if fact_like(text) or QUESTION.search(text) or POLITE_READ.search(text):return nochange('Are you asking me to retrieve information or make a change? I won’t change anything based on a question or factual statement')
    if not chosen and not REQUEST.search(text) and not reliability.followup(text):
        # A short activity fragment may imply a request, but never silently authorize
        # a domain. Preserve it for an explicit choice rather than requiring magic words.
        if op in ('create_event','add_task') and title and d.grounded(title,text) and not UNCERTAIN.search(text) and not re.search(r'\b(?:send|buy|pay|transfer|order)\b',text,re.I):
            return choose(agent,db,scope,text,a,('add_task','create_event'))
        return fallback(text)
    if re.search(r'\b(?:and then|then also|as well as)\b',text,re.I):return nochange('I see more than one activity. Which change should I make first?')
    if UNCERTAIN.search(text) or re.search(r'\b(?:instead of|rather than|not a|no longer)\b',text,re.I):return nochange('What change should I make exactly? I won’t act on an uncertain or conditional request')
    hint=hints(text)
    if not chosen and hint is None and op in ('create_event','add_task') and title and d.grounded(title,text):return choose(agent,db,scope,text,a,('add_task','create_event'))
    if not chosen and hint and ((hint=='task' and op.endswith('_event')) or (hint=='event' and op.endswith('_task'))):
        if op in ('create_event','add_task'):return choose(agent,db,scope,text,a,('add_task','create_event'))
        return nochange('Which existing item did you mean: a reminder or a calendar event?')
    if not title or not d.grounded(title,text):
        if reliability.followup(text) and previous.get('id') and title==previous.get('title'):pass
        else:return nochange('Which activity or existing item should I '+('change' if op in reliability.MUTATIONS else 'add')+'? I couldn’t verify the name')
    # Do not silently discard recurrence, approximate/compound time, timezone, or explicit
    # destinations. Existing fast paths cover supported versions; otherwise clarify.
    if UNSUPPORTED_TIME.search(text) or d.HOLIDAY.search(text):return nochange('I understand the '+('reminder' if op.endswith('_task') else 'calendar')+' request for '+title+'. What exact date and time should I use? This timing or repeat pattern needs clarification')
    if re.search(r'\b(?:UTC|GMT|EST|EDT|CST|CDT|MST|MDT|PST|PDT|eastern time|central time|pacific time|mountain time|time zone)\b',text,re.I):return nochange('Please give the date and time in the household’s local time zone')
    # Determine explicit destination independently; unsupported names never default silently.
    dest=None
    if re.search(r'\b(?:calendar|reminder list)\b',text,re.I):
        for name in dict.fromkeys([agent.CFG['calendar']]+agent.CFG.get('read_calendars',[])):
            if re.search(r'\b(?:on|in|to)\s+(?:the\s+)?'+re.escape(name)+r'(?:\s+calendar)?\b',text,re.I):
                if dest and dest!=name:return nochange('Which calendar should I use?')
                dest=name
        if not dest and re.search(r'\b(?:on|in|to)\s+(?:the\s+)?(?!(?:our|my|the)\s+calendar\b)[\w@.]+(?: [\w@.]+){0,3} calendar\b',re.sub(r'\b(?:on|in|to) (?:our |my |the )?calendar\b','',text,flags=re.I),re.I):return nochange('Which configured calendar should I use?')
    if dest and op.endswith('_task'):return nochange('Should this go on the calendar or in Reminders?')
    try:fields,spans=cv.extract(agent,text)
    except ValueError as exc:return nochange(str(exc))
    if op in ('create_event','add_task') and (cv.DATE.search(title) or cv.SINGLE.search(title)):return nochange('What is the activity name, without its date or time?')
    if re.search(r'\b(?:at|from|starting at)\s+\d{1,2}(?:\b|:)',text,re.I) and not fields['time']:return nochange('What time should I use? Please include AM or PM')
    if op in ('delete_event','delete_task','complete_task','rename_task') and any(fields.values()):return nochange('Which exact existing item should I change? Please name it without an ambiguous date or time')
    action=cv.action(agent,op,title=title,**fields)
    if dest:action['_calendar']=dest
    if op=='rename_task':
        value=a.get('value')
        if not value or not d.grounded(value,text):return nochange('What should the new reminder name be?')
        action['new_title']=value
    if op=='create_event':
        action['all_day']=bool(re.search(r'\ball[- ]day\b',text,re.I))
        if action['all_day'] and (fields['time'] or fields['duration']):return nochange('Should this be all day or timed?')
    if op=='add_task' and (fields['duration'] or re.search(r'\ball[- ]day\b',text,re.I)):return nochange('Should this be a timed calendar event or a reminder?')
    # Semantic edits bind a verified prior ID only for explicit recent references;
    # other named edits use the existing unique-target lookup at preview/confirmation.
    if reliability.followup(text):
        if not previous.get('id') or title!=previous.get('title'):return nochange('Which existing event or reminder should I change?')
        expected='update_event' if previous['op'] in ('create_event','update_event') else 'reschedule_task' if previous['op'] in ('add_task','reschedule_task') else None
        if op!=expected:return nochange('Which existing item should I change? I won’t create a new one')
        action.update(_target_id=previous['id'],_target_calendar=previous.get('calendar'),_original_start=previous.get('start'))
    if op in reliability.MUTATIONS and not reliability.mutation_request(text) and not re.search(r'\b(?:rename|cross off|check off|shift|mark|cancel|delete|remove|complete)\b',text,re.I):return nochange('What change should I make to the existing item?')
    if op in ('create_event','add_task') and reliability.mutation_request(text) and re.match(r'^(?:could you |can you |would you |please )?(?:move|shift|push|postpone|reschedule|change|update|extend|shorten|cancel|delete|remove|complete|rename)\b',text,re.I):return nochange('Which existing item should I change? I won’t create a new one')
    if op=='update_event' and re.search(r'\b(?:extend|shorten|another)\b',text,re.I):
        if not fields['duration']:return nochange('How many minutes or hours should I change the duration by?')
        action['extra_minutes']=fields['duration']*(-1 if re.search(r'\bshorten\b',text,re.I) else 1);action['duration']=None
    missing='date' if (op=='create_event' or op=='add_task' and (fields['time'] or NOTIFY.search(text))) and not fields['date'] else 'time' if op=='create_event' and not action['all_day'] and not fields['time'] else None
    if missing:return clarify_time(agent,db,scope,action,missing)
    return d.offer(agent,db,scope,[action])

def clarify_time(agent,db,scope,action,field):
    d.put(db,scope,{'kind':'clarify_time','action':action,'field':field})
    return f'What {field} should I use for {action["title"]}? '+('Give a date, such as tomorrow or December 10.' if field=='date' else 'Include AM or PM.')+' No changes made yet.'

def answer_time(agent,db,scope,data,text):
    # Only a standalone temporal answer may advance the pending state. A new request
    # retires it and is evaluated normally by the main router.
    action=dict(data['action']);field=data['field']
    try:fields,spans=cv.extract(agent,text)
    except ValueError as exc:return nochange(str(exc)) if re.match(r'^(?:at |on )?\d',text) else None
    if not spans:return None
    residue=cv.clean_title(text,spans)
    if residue and not re.fullmatch(r'(?:at|on|please|works|is good|at that time)',residue,re.I):return None
    if not fields.get(field):return clarify_time(agent,db,scope,action,field)
    for k,v in fields.items():
        if v is not None:
            if action.get(k) is not None and action[k]!=v:return nochange('That answer conflicts with the earlier '+k+'; please restate the change')
            action[k]=v
    if action['action']=='create_event' and not action.get('time') and not action.get('all_day'):return clarify_time(agent,db,scope,action,'time')
    return d.offer(agent,db,scope,[action])

def choose(agent,db,scope,text,a,options):
    # A clarification never authorizes a write; the selected action still requires preview.
    d.put(db,scope,{'kind':'choose_intent','request':text,'candidate':a,'options':list(options)})
    if set(options)=={'add_task','create_event'}:
        return 'Did you mean a reminder notification or an event on the calendar? Reply reminder or calendar event. No changes made yet.'
    return 'Do you want me to create a new '+('reminder' if 'add_task' in options else 'calendar event')+' or look up existing entries? Reply create it or look it up. No changes made yet.'

def answer_choice(agent,db,scope,data,text):
    low=text.casefold().strip(' .!?');options=data['options'];op=None
    if low in ('reminder','a reminder','notification','remind me'):op='add_task'
    elif low in ('calendar event','event','calendar','an event'):op='create_event'
    elif low in ('create it','add it','create a new one'):op=next((x for x in options if x in ('add_task','create_event')),None)
    elif low in ('look it up','show me','look up existing entries'):op=next((x for x in options if x in READS),None)
    if op not in options:
        if low in ('yes','sure','ok','okay','both','no') or re.match(r'^(?:(?:at|on) )?(?:\d|today|tomorrow|noon|midnight|'+cv.WEEK+r')\b',low):
            return choose(agent,db,scope,data['request'],data['candidate'],options)
        return None
    source=data['request'];a=data['candidate']
    if op in READS:return reads.execute_read(agent,db,scope,source,op)
    if a.get('title') and d.grounded(a['title'],source):return resolve(agent,db,scope,source,{**a,'action':op},{},chosen=op)
    return route(agent,db,scope,source,chosen=op)

def answer_fact_property(agent,db,scope,data,text):
    low=text.strip(' .!?').casefold()
    selected='home' if low in ('main residence','primary residence','home','our house','main house') else 'rental' if low in ('rental property','rental','rental house') else None
    if selected:return fact_offer(agent,db,scope,data['request'],data['candidate'],selected_property=selected)
    if low in ('yes','okay','ok','both','sure'):
        d.put(db,scope,data);return 'Which property: main residence or rental property? No changes made yet.'
    return None


def domain_help(agent,db,scope,text,a):
    op=a['action'];title=a.get('title');title=title if title and d.grounded(title,text) else 'the item'
    if op=='external_action':return nochange('I can help draft a message or track a reminder, but cannot send, buy, pay or make external commitments')
    prop=upgrade.prop(text)
    if op=='maintenance_report':
        if prop not in ('home','rental'):return nochange('Which property was the work completed at: main residence or rental property?')
        return nochange('I understood this as completed maintenance, not a reminder. Which exact work was completed on '+title+', and what was the actual completion date?')
    if op=='maintenance_setup':return nochange('I understood this as recurring maintenance. Which property, what upkeep should recur, and at what interval?')
    if op=='asset_declaration':return nochange('I understood this as equipment inventory. Which equipment should I register, and at which property?')
    return nochange('I understood this as contractor service coordination. Which service or existing case should I help with? I can draft or track it, not contact the contractor')

def route(agent,db,scope,text,previous=None,chosen=None):
    # This branch is terminal: never retry through an unrelated interpreter.
    text=text.strip();previous=previous or {}
    if not d.authorized(agent,scope):return nochange('Household changes and semantic lookups require an authorized chat')
    if d.SECRET.search(text):return nochange('Please don’t share credentials or account numbers in household chat')
    if ACK.fullmatch(text):return fallback(text)
    if len(text)>1200:return nochange('Please send one shorter household request at a time')
    recent={k:previous[k] for k in ('op','title','date','start','end') if k in previous} if reliability.followup(text) else None
    try:
        a=classify(agent,text,recent,chosen=chosen) if chosen else classify(agent,text,recent)
        if set(a)!=set(PROPS) or a.get('action') not in OPS or any(a[k] is not None and (not isinstance(a[k],str) or len(a[k])>500) for k in ('title','value','query','evidence')):raise ValueError('Invalid decision')
    except Exception as exc:
        logging.warning('Unified intent unavailable: %s',type(exc).__name__)
        return fallback(text,agent=agent)
    op=a['action']
    if op in ('other','clarify'):return fallback(text,agent=agent)
    if chosen and op!=chosen:return fallback(text)
    if not a.get('evidence') or not d.grounded(a['evidence'],text):return nochange('I couldn’t verify the interpretation against your message. '+fallback(text).split(' No changes made.')[0])
    if op in READS:
        if fact_like(text):return fallback(text)
        if possible_write(text):
            kind=hints(text);return choose(agent,db,scope,text,a,('add_task','reminders') if kind=='task' else ('create_event','calendar'))
        if not reads.is_read(text) and not POLITE_READ.search(text):return fallback(text)
        return reads.execute_read(agent,db,scope,text,op,a.get('query'))
    if op in DOMAIN_HELP:return domain_help(agent,db,scope,text,a)
    if op=='fact':return fact_offer(agent,db,scope,text,a)
    return resolve(agent,db,scope,text,a,previous,chosen=chosen)
