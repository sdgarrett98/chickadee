"""Bounded, deterministic calendar/reminder language. No model-generated calendar writes."""
import datetime as dt, re, json, time, contextvars
from zoneinfo import ZoneInfo
ANCHOR=contextvars.ContextVar('request_timestamp',default=None)
WEEK=r'monday|tuesday|wednesday|thursday|friday|saturday|sunday'
MONTH=r'january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec'
DATE=re.compile(r'\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{4})?|(?:'+MONTH+r')\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?|today|tomorrow|yesterday|(?:(?:next|this) )?(?:'+WEEK+r'))\b',re.I)
CLOCK=r'(?:\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?|(?:[01]\d|2[0-3]):[0-5]\d|noon|midnight)'
SHORT=r'(?:\d{1,2}(?::\d{2})?\s*(?:[ap]\.?m\.?)?|noon|midnight)'
RANGE=re.compile(r'(?<![\w:/-])('+SHORT+r')\s*(?:[-–—]|\bto\b|\buntil\b)\s*('+SHORT+r')(?![\w:/-])',re.I)
SINGLE=re.compile(r'(?<![\w:/-])('+CLOCK+r')(?![\w:/-])',re.I)
DUR=re.compile(r'\b(?:for\s+)?(\d+(?:\.\d+)?|one|two|three|four|five|six|half(?: an?)?|an?|quarter of an)\s*(hours?|hrs?|minutes?|mins?)\b',re.I)
REL=re.compile(r'\bin\s+(\d+|one|two|three|four|five|ten|fifteen|twenty|thirty|half an?|an?)\s*(minutes?|mins?|hours?|hrs?)\b',re.I)
CORR=re.compile(r'^(?:actually\b|wrong time\b|incorrect time\b|make it\b|move it\b|change it\b|it should\b|instead\b|not that time\b|give (?:us|me) another\b)|\b(?:wrong time|incorrect time|was scheduled incorrectly|should be from)\b',re.I)
CREATE=re.compile(r'^(?:please\s+)?(?:schedule|book|create|add|put)\s+',re.I)
UPDATE=re.compile(r'^(?:please\s+)?(?:move|reschedule|change|update|correct|fix|push|postpone|extend|shorten)\s+',re.I)
REMIND=re.compile(r'^(?:please\s+)?remind (?:me|us)(?:\s+to)?\s+',re.I)
NUM={'one':1,'two':2,'three':3,'four':4,'five':5,'six':6,'ten':10,'fifteen':15,'twenty':20,'thirty':30,'a':1,'an':1,'half':.5,'half a':.5,'half an':.5,'quarter of an':.25}
class Clarify(ValueError): pass

def init(db):
    db.execute('CREATE TABLE IF NOT EXISTS pending_12(scope TEXT PRIMARY KEY, data TEXT NOT NULL, ts REAL NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS stamps_12(channel TEXT, external TEXT, sent REAL, PRIMARY KEY(channel,external))')

def anchor(agent):
    v=ANCHOR.get(); return dt.datetime.fromtimestamp(v,agent.ZONE) if v is not None else agent.now()

def stamp(db,channel,external,value):
    init(db)
    try:
        v=float(value) if isinstance(value,(int,float)) else dt.datetime.fromisoformat(value.replace('Z','+00:00')).timestamp()
        if not 0<v<=time.time()+300: return
    except (ValueError,TypeError,AttributeError,OverflowError): return
    db.execute('INSERT OR IGNORE INTO stamps_12 VALUES(?,?,?)',(channel,str(external),v))

def queued_handle(agent,db,scope,text,channel,external):
    init(db); row=db.execute('SELECT sent FROM stamps_12 WHERE channel=? AND external=?',(channel,str(external))).fetchone()
    token=ANCHOR.set(row[0] if row else None)
    try:
        # Never apply delayed, potentially stale commands lacking an original timestamp.
        if not row and channel in ('telegram','imessage') and re.search(r'\b(today|tomorrow|yesterday|in \d+ (?:minutes|hours))\b',text,re.I):
            return 'I do not have the original message time. Please resend that request so I use the correct date.'
        return agent.handle(db,scope,text)
    finally: ANCHOR.reset(token)

def amount(m):
    n=NUM.get(m[1].lower()); n=float(m[1]) if n is None else n
    val=n*(60 if m[2].lower().startswith('h') else 1)
    if isinstance(val,float) and not val.is_integer(): raise Clarify('Use a whole number of minutes.')
    return int(val)

def clock_options(s):
    s=s.lower().replace('.','').strip()
    if s in ('noon','midnight'): return [720 if s=='noon' else 0]
    m=re.fullmatch(r'(\d{1,2})(?::(\d{2}))?\s*([ap]m)?',s)
    if not m: raise Clarify('Please give a valid time.')
    h,n,p=int(m[1]),int(m[2] or 0),m[3]
    if n>59 or h>23 or (p and not 1<=h<=12): raise Clarify('Please give a valid time.')
    if p: return [(h%12+(12 if p=='pm' else 0))*60+n]
    if h>12 or h==0 or (m[2] and len(m[1])==2 and m[1].startswith('0')): return [h*60+n]
    return [h%12*60+n,h%12*60+n+720]

def fmt(n): return f'{n//60:02d}:{n%60:02d}'

def pair(a,b):
    aa,bb=clock_options(a),clock_options(b)
    if len(aa)>1 and len(bb)>1: raise Clarify('Please include AM or PM for the time range.')
    choices=[(x,y-x) for x in aa for y in bb if y>x]
    if len(choices)>1: choices=[p for p in choices if p[1]<=720]
    if len(choices)!=1: raise Clarify('Please clarify the start and end times. Overnight events need explicit separate dates.')
    return fmt(choices[0][0]),choices[0][1]

def extract(agent,text):
    now=anchor(agent); days=[]; spans=[]
    for m in DATE.finditer(text):
        v=m[0].lower()
        if '/' in v:
            p=list(map(int,v.split('/'))); d=dt.date(p[2] if len(p)==3 else now.year,p[0],p[1])
        elif v in ('today','tomorrow','yesterday'): d=now.date()+dt.timedelta(days={'today':0,'tomorrow':1,'yesterday':-1}[v])
        elif re.fullmatch(r'(?:(?:next|this) )?(?:'+WEEK+r')',v):
            wd=list(WEEK.split('|')).index(v.split()[-1]); delta=(wd-now.weekday())%7
            if v.startswith('next '): delta=7-now.weekday()+wd
            d=now.date()+dt.timedelta(days=delta)
        elif re.match(r'^(?:'+MONTH+r')\s',v):
            mm=re.fullmatch(r'([a-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?',v)
            month=['jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec'].index(mm[1][:3])+1
            d=dt.date(int(mm[3]) if mm[3] else now.year,month,int(mm[2]))
            if not mm[3] and d<now.date(): raise Clarify('That month/day is in the past this year. Please include the year.')
        else: d=dt.date.fromisoformat(v)
        days.append(d.isoformat()); spans.append(m.span())
    if len(set(days))>1: raise Clarify('The dates disagree. Which date did you mean?')
    masked=list(text)
    for a,b in spans: masked[a:b]=' '*(b-a)
    masked=''.join(masked)
    ranges=[m for m in RANGE.finditer(masked) if re.search(r'[ap]m|[ap]\.m|:|noon|midnight',m[0],re.I)]
    if len(ranges)>1: raise Clarify('Please send one time range at a time.')
    clock=None; duration=None
    if ranges:
        m=ranges[0]; clock,duration=pair(*m.groups()); spans.append(m.span()); masked=masked[:m.start()]+' '*(m.end()-m.start())+masked[m.end():]
    singles=list(SINGLE.finditer(masked))
    for m in singles:
        options=clock_options(m[0]);
        if len(options)!=1: raise Clarify('Please specify AM or PM.')
        v=fmt(options[0]);
        if clock and v!=clock: raise Clarify('The start times disagree. Which time did you mean?')
        clock=v; spans.append(m.span())
    relative=list(REL.finditer(text)); durations=[m for m in DUR.finditer(text) if not any(r.start()<=m.start()<r.end() for r in relative)]
    if len(relative)>1: raise Clarify('Please give one reminder time.')
    if relative:
        if days or clock: raise Clarify('The relative and explicit times disagree.')
        when=(now.astimezone(dt.timezone.utc)+dt.timedelta(minutes=amount(relative[0]))).astimezone(agent.ZONE)
        days=[when.date().isoformat()];clock=when.strftime('%H:%M');spans.append(relative[0].span())
    for m in durations:
        v=amount(m)
        if duration is not None and duration!=v: raise Clarify('The time range and duration disagree. Which is correct?')
        duration=v; spans.append(m.span())
    return dict(date=days[0] if days else None,time=clock,duration=duration),spans

def action(agent,op,**kw): return {**dict.fromkeys(agent.FIELDS),'action':op,**kw}

def clean_title(text,spans):
    out=list(text)
    for a,b in spans: out[a:b]=' '*(b-a)
    t=' '.join(''.join(out).split()).strip(' ,.!?()')
    t=re.sub(r'\b(?:to|on|in) (?:our |my |the )?(?:calendar|reminders|projects|project list)\b','',t,flags=re.I)
    t=re.sub(r'(?:\b(?:on|to|in|at|from|for|starting|by|until)\s*)+$','',t,flags=re.I).strip(' ,.!?()')
    t=re.sub(r'^(?:an? )?(?:calendar )?event (?:called|named) ','',t,flags=re.I)
    t=re.sub(r'\s*\(\s*\)\s*',' ',t)
    return ' '.join(t.split()).strip(' ,.!?()')

def plan(agent,text,prev=None,pending=None):
    t=text.strip(); low=t.casefold(); prev=prev or {}; c=CREATE.match(t); u=UPDATE.match(t); r=REMIND.match(t)
    bare=bool(re.match(r'^(?:(?:at|on)\s+)?(?:\d{1,2}(?::\d{2})?\s*(?:[ap]m|[-–—]|to\b)|today\b|tomorrow\b|(?:'+WEEK+r')\b|noon\b|midnight\b)',t,re.I))
    correction=bool(CORR.search(t)) or bare
    if re.match(r'^(?:what|when|where|which|who|how|do |are |is |find |show |list |tell me)',t,re.I): return None
    # Explicit reminders may track checking email; never interpret email evidence as a write.
    guard_text=re.sub(r'\bcheck (?:my |our |the )?emails?\b','check messages',t,flags=re.I) if r else t
    if re.search(r'\b(?:emails?|inbox|proposals?|attachments?|documents?|memory|saved fact|finances|spending)\b',guard_text,re.I): return None
    recurring=None; all_day=False
    if re.search(r'\b(?:every|each|recurring|repeat)\b',t,re.I):
        # Keep completion-based maintenance on its existing separate record path.
        if not c or re.search(r'\b(?:maintenance|filters?|gutters?|remind|task|projects?)\b',t,re.I): return None
        import interpretation
        recurring=interpretation.recurrence(t)
        if not recurring: raise Clarify('Please specify a supported recurrence.')
        t=re.sub(r'\b(?:every|each)\s+(?=(?:'+WEEK+r')\b)','',t,flags=re.I)
        t=re.sub(r'\b(?:every|each) (?:day|week|month|year)\b|\b(?:daily|weekly|monthly|yearly|annually)\b','',t,flags=re.I)
        low=t.casefold(); c=CREATE.match(t)
    if c and re.search(r'\ball[- ]day\b',t,re.I):
        all_day=True;t=re.sub(r'\ball[- ]day\b','',t,flags=re.I);low=t.casefold();c=CREATE.match(t)
    task=bool(r or re.search(r'\b(?:reminders?|tasks?|projects?|due)\b',t,re.I))
    explicit_event=bool(re.search(r'\b(?:calendar|event|appointment|meeting)\b',t,re.I))
    calendar=bool(c and (explicit_event or c[0].strip().lower() in ('schedule','book'))) or bool(u and (explicit_event or not task)) or correction
    delete=re.match(r'^(?:please )?(cancel|delete|remove|complete|mark|rename)\s+(.+)$',t,re.I)
    if delete and not correction:
        verb,target=delete[1].lower(),delete[2].strip(' .!?')
        if verb=='rename':
            m=re.fullmatch(r'(.+?)\s+to\s+(.+)',target,re.I)
            if not m or not task: return None
            title=re.sub(r'\s+(?:task|reminder)$','',m[1],flags=re.I); title=re.sub(r'^(?:the|our|my) ','',title,flags=re.I)
            return action(agent,'rename_task',title=title,new_title=m[2])
        if verb=='mark':
            m=re.fullmatch(r'(.+?)\s+(?:as )?(?:done|complete|completed)',target,re.I)
            if not m:return None
            target=m[1];verb='complete'
        if verb in ('cancel','delete','remove') and not (task or explicit_event): return None
        op='complete_task' if verb=='complete' else 'delete_task' if task and not explicit_event else 'delete_event'
        title=re.sub(r'\s+(?:event|appointment|meeting|task|reminder)$','',target,flags=re.I);title=re.sub(r'^(?:the|our|my) ','',title,flags=re.I)
        if title.casefold() in ('it','that'):
            if not prev.get('id') or (op.endswith('_event') and prev.get('op') not in ('create_event','update_event')) or (op.endswith('_task') and prev.get('op') not in ('add_task','reschedule_task','rename_task')): raise Clarify('Which item do you mean?')
            return action(agent,op,title=prev['title'],_target_id=prev['id'],_target_calendar=prev.get('calendar'),_original_start=prev.get('start'))
        if not title: raise Clarify('Which item do you mean?')
        return action(agent,op,title=title)
    if not (calendar or r or (c and task) or (u and task)): return None
    if task and not r and not (c and not explicit_event) and not (u or correction): return None
    if re.search(r'\b(?:maybe|possibly|if|unless|or|not sure|do not|don.t|invite|send|email|call them|contact|submit)\b',guard_text,re.I): raise Clarify('Please specify the exact change you want.')
    # Resolve explicit calendar selection before temporal extraction.
    dest=None; s=t
    for name in dict.fromkeys([agent.CFG['calendar']]+agent.CFG.get('read_calendars',[])):
        pattern=r'\b(?:on|in|to)\s+(?:the\s+)?'+re.escape(name)+r'(?:\s+calendar)?\b'
        match=re.search(pattern,s,re.I)
        if match:
            if dest and dest!=name: raise Clarify('Which calendar should I use?')
            dest=name;s=s[:match.start()]+' '*(match.end()-match.start())+s[match.end():]
    if re.search(r'\b(?:on|in|to)\s+(?:the\s+)?(?!(?:our|my|the)\s+calendar\b)[\w@.]+(?: [\w@.]+){0,3} calendar\b',re.sub(r'\b(?:on|in|to) (?:our |my |the )?calendar\b','',s,flags=re.I),re.I):
        raise Clarify('Please select one of the configured calendars by its exact name.')
    fields,spans=extract(agent,s)
    if re.search(r'\b(?:all.day|overnight|next week|this weekend)\b',s,re.I): raise Clarify('Please use an exact date and start/end time for this event.')
    named=re.match(r'^(?:the\s+)?(.+?)\s+(?:event|appointment|meeting)\s+(?:was|is|should|needs)',s,re.I)
    if pending and not (c or u or r or named) and bare and any(fields.values()):
        residue=clean_title(s,spans)
        if residue and not re.fullmatch(r'(?:at|on|from|for|starting at|please|works|is good)',residue,re.I): raise Clarify('Please answer the pending question with just the date or time, or say cancel that request.')
        a=dict(pending); a.update({k:v for k,v in fields.items() if v is not None}); return a
    if correction or u:
        if r: return None
        if named: title=named[1].strip(); ident=None
        elif u:
            title=clean_title(s[u.end():],[(max(0,a-u.end()),b-u.end()) for a,b in spans if b>u.end()]);title=re.split(r'\s+(?:to|by|at|from)\s*$',title,flags=re.I)[0];title=re.sub(r'^(?:the|our|my) ','',title,flags=re.I);title=re.sub(r'\s+(?:event|appointment|meeting|reminder|task)$','',title,flags=re.I);ident=None
            if title.lower() in ('it','that','the time','time',''): title=None
        else: title=None;ident=None
        if not title:
            if not prev.get('id') or prev.get('op') not in ('create_event','update_event','add_task','reschedule_task'): raise Clarify('Which existing event or reminder should I change? No new item was created.')
            title=prev['title'];ident=prev['id'];task=prev['op'] in ('add_task','reschedule_task')
        op='reschedule_task' if task and not explicit_event else 'update_event'
        a=action(agent,op,title=title,**fields)
        if ident and correction and not u:
            # A leading clock, date, or "actually" alone is never authority to reschedule.
            residue=clean_title(s,spans).casefold()
            exact=bool(re.fullmatch(r"(?:wrong time|incorrect time)",residue)) and '?' not in s
            same=False
            if not residue and prev.get('start') and prev.get('end') and all(fields.values()):
                original=dt.datetime.fromisoformat(prev['start']).astimezone(agent.ZONE)
                same=(fields['date']==original.date().isoformat() and original.strftime('%H:%M')==fields['time']
                      and dt.datetime.fromisoformat(prev['end'])-original==dt.timedelta(minutes=fields['duration']))
            if not (exact or same):
                raise Clarify('Which item would you like to move? Please give its name and new time.')
        if ident:a['_target_id']=ident;a['_target_calendar']=prev.get('calendar');a['_original_start']=prev.get('start')
        if dest:a['_calendar']=dest
        if re.search(r'\b(?:extend|shorten|another)\b',s,re.I):
            if fields['duration'] is None: raise Clarify('How much longer or shorter?')
            a['extra_minutes']=fields['duration']*(-1 if 'shorten' in low else 1);a['duration']=None
        if not any(a.get(k) is not None for k in ('date','time','duration','extra_minutes')): raise Clarify('What date, time or duration should change?')
        return a
    prefix=r or c
    title=clean_title(s[prefix.end():],[(max(0,a-prefix.end()),b-prefix.end()) for a,b in spans if b>prefix.end()]);title=re.sub(r'^(?:(?:at|on|in|for)\s+)?to\s+','',title,flags=re.I);title=re.sub(r'^(?:an? )?(?:reminder|task) (?:to|for) ','',title,flags=re.I)
    # No unparsed clock fragments may silently enter a title.
    if re.search(r'\b(?:at|from|starting at)\s+\d{1,2}\b|(?<![\w-])\d{1,2}\s*[-–]\s*\d{1,2}(?![\w-])',title,re.I): raise Clarify('Please give an explicit AM or PM time.')
    if not title or re.fullmatch(r'(?:\w+ )?(?:tasks?|reminders?|projects?|events?)',title,re.I): raise Clarify('What should I call this item?')
    if r or task and not explicit_event:
        if not fields['date'] and re.search(r'\b(?:around|near|before|after|by|sometime|next month|next week|this weekend|next weekend|later this|later next|next year|this spring|this summer|this fall|this winter|in a few|in several|in \w+ (?:days?|weeks?|months?))\b',s,re.I):return None
        if fields['time'] and not fields['date']:
            today=anchor(agent);day=today.date();
            if fields['time']<=today.strftime('%H:%M'): day+=dt.timedelta(days=1)
            fields['date']=day.isoformat()
        return action(agent,'add_task',title=title,date=fields['date'],time=fields['time'])
    if all_day and (fields['time'] or fields['duration']): raise Clarify('An all-day event cannot also have a time or duration.')
    a=action(agent,'create_event',title=title,all_day=all_day,recurrence=recurring,**fields)
    if dest:a['_calendar']=dest
    return a

def pending_get(db,scope):
    init(db);row=db.execute('SELECT data,ts FROM pending_12 WHERE scope=?',(scope,)).fetchone()
    return json.loads(row[0]) if row and time.time()-row[1]<600 else None

def pending_set(db,scope,a):
    with db: db.execute('INSERT OR REPLACE INTO pending_12 VALUES(?,?,?)',(scope,json.dumps(a),time.time()))

def pending_clear(db,scope):
    with db:db.execute('DELETE FROM pending_12 WHERE scope=?',(scope,))

def retire_legacy(db):
    """Prevent pre-upgrade queued commands/context from creating new unintended writes."""
    init(db)
    if db.execute("SELECT value FROM meta_10 WHERE key='reliability_migrated_12'").fetchone(): return
    with db:
        db.execute("UPDATE channel_queue_10 SET state='reply',reply='This request predates the reliability upgrade. No new change was made; please resend it if still needed.' WHERE state='queued' AND NOT EXISTS (SELECT 1 FROM stamps_12 WHERE channel=channel_queue_10.channel AND external=channel_queue_10.external_id)")
        db.execute("UPDATE inbox_v2 SET status='reply',reply='This request predates the reliability upgrade. No new change was made; please resend it if still needed.' WHERE status='queued' AND NOT EXISTS (SELECT 1 FROM stamps_12 WHERE channel='imessage' AND external=CAST(inbox_v2.id AS TEXT))")
        db.execute('DELETE FROM context_v2')
        db.execute('UPDATE undo_v4 SET done=1 WHERE done=0')
        db.execute("INSERT INTO meta_10 VALUES('reliability_migrated_12','1')")
