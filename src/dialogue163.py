"""Interpretation bridge: literal facts, holiday resolution and scoped review of semantic writes.
No model output is executed without a concrete preview and explicit approval.
"""
import datetime as dt, re, json, time, secrets
import conversation12 as cv

TTL=600
WRITE={'create_event','add_task','update_event','reschedule_task','rename_task','complete_task','delete_task','delete_event'}
SECRET=re.compile(r'\b(?:passwords?|passcodes?|secrets?|api keys?|social security|ssn|account numbers?|routing numbers?|pins?|credentials?|access codes?|recovery codes?)\b',re.I)
UNSURE=re.compile(r'\b(?:maybe|might|possibly|perhaps|not sure|if|unless|or|do not|don.t|never|hypothetical|pretend|imagine)\b',re.I)
DIM=r'(?<![\w.])\d+(?:\.\d+)?\s*[x×✕]\s*\d+(?:\.\d+)?\s*[x×✕]\s*\d+(?:\.\d+)?(?:\s*(?:inches|inch|in\.?|"))?(?![\w.])'
HOL=r"(?:mother['’]?s day|father['’]?s day|thanksgiving(?: day)?|christmas(?: day)?|new year['’]?s day|memorial day|labor day|independence day|fourth of july)"
HOLIDAY=re.compile(r'\b'+HOL+r'\b',re.I)


def init(db):
    db.execute('CREATE TABLE IF NOT EXISTS dialogue_163(scope TEXT PRIMARY KEY, token TEXT NOT NULL, expires REAL NOT NULL, data TEXT NOT NULL)')


def retire_rc3(db):
    """Retire unapproved plans created under the prior interpretation policy once."""
    with db:
        if db.execute("SELECT 1 FROM meta_10 WHERE key='dialogue_migrated_164'").fetchone():return
        for table in ('dialogue_163','pending_12','proposals_16','case_focus_162','context_v2'):
            db.execute('DELETE FROM '+table)
        db.execute("INSERT INTO meta_10 VALUES('dialogue_migrated_164','1')")


def authorized(agent,scope):
    from live_email15 import authorized as check
    return check(agent,scope)


def normalize_request(text):
    # Politeness is not a read intent. Only strip a wrapper around an actual imperative.
    t=text.strip()
    m=re.match(r'^(?:(?:can|could|would|will) you(?: please)?|please)\s+(?=(?:remind|set|schedule|book|add|create|put|move|reschedule|change|update|rename|cancel|delete|remove|complete|mark|remember|save|note)\b)',t,re.I)
    if m:t=t[m.end():].rstrip('?').strip()
    m=re.match(r'^(?:set|make|create|add)\s+(?:me |us )?(?:a |an |the )?reminder\s+(?:for\s+)?',t,re.I)
    if m:t='Remind me '+t[m.end():]
    return t


def dimension(value):
    if not re.fullmatch(DIM,value.strip(),re.I):return None
    nums=re.findall(r'\d+(?:\.\d+)?',value)
    from decimal import Decimal
    return ' x '.join(format(Decimal(n).normalize(),'f') for n in nums)


def grounded(value,text):
    # Preserve the old literal gate for generic values; accept equivalent dimension tokens
    # without stripping arbitrary punctuation from numeric values or inventing units.
    d=dimension(value)
    if d:
        for m in re.finditer(DIM,text,re.I):
            if dimension(m[0])==d:
                model_units=bool(re.search(r'(?:inch(?:es)?|\bin\.?|\")\s*$',value,re.I))
                source_units=bool(re.search(r'(?:inch(?:es)?|\bin\.?|\")\s*$',m[0],re.I))
                if not model_units or source_units:return True
        return False
    # Explicit full-year US dates may be rendered in different formats.
    from dateutil.parser import parse
    date_pattern=r'\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|(?:'+cv.MONTH+r')\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4}))\b'
    if re.fullmatch(date_pattern,value.strip().rstrip('.'),re.I):
        try:
            target=parse(value.strip().rstrip('.')).date()
            return any(parse(m[0]).date()==target for m in re.finditer(date_pattern,text,re.I))
        except ValueError:return False
    phone_pattern=r'(?<![\w\d])(?:\+?1[ .-]?)?\(?[2-9]\d{2}\)?[ .-]?\d{3}[ .-]?\d{4}(?![\w\d])'
    if re.fullmatch(phone_pattern,value.strip()):
        digits=lambda x:re.sub(r'\D','',x)[-10:]
        return any(digits(m[0])==digits(value) for m in re.finditer(phone_pattern,text))
    # Literal substring on token boundaries; preserve decimal points, hyphens and digits.
    # Whitespace/case changes are harmless, punctuation inside identifiers is not.
    v=' '.join(value.casefold().split()).strip(' ,;')
    s=' '.join(text.casefold().split())
    def match(literal):
        return bool(literal and re.search(r'(?<!\w)(?<!\d\.)'+re.escape(literal)+r'(?!\w|\.\d)',s))
    return match(v) or (v.endswith('.') and match(v[:-1]))


def fact_parts(agent,text):
    """High precision typed declarations; no model, no inferred units or property."""
    import upgrade
    p=upgrade.prop(text)
    if p not in ('home','rental'):return None
    if '?' in text or UNSURE.search(text) or SECRET.search(text):return None
    t=re.sub(r'^(?:remember(?: that)?|note that|save (?:this|that)[: ,]*)\s*','',text,flags=re.I).strip().rstrip('.')
    # Strip explicit property phrase and its adjacent grammar, retain subject/value.
    place=r'(?:the |our )?(?:main residence|primary residence|primary home|main house|our house|rental(?: property| house)?)'
    t=re.sub(r'\b(?:at|of|for|in)\s+'+place+r'\b','',t,flags=re.I)
    t=re.sub(r'^(?:at |for )?'+place+r'\s*[,;:]?\s*','',t,flags=re.I)
    t=' '.join(t.split()).strip()
    fm=re.fullmatch(r'(?:the |our )?(?:(?:hvac|air|furnace) )?filter(?: size| dimensions)?\s+(?:is|are|measures?)\s+('+DIM+r')',t,re.I)
    if fm:
        value=fm[1]
        return upgrade.PROPERTIES[p]+': HVAC filter size',dimension(value)+(' inches' if re.search(r'(?:inch(?:es)?|\bin\.?|\")\s*$',value,re.I) else '')
    wm=re.fullmatch(r'(?:has (?:a |an )?|the |our )?water heater\s+(?:(?:installation date|installation) (?:is|was)|(?:was )?installed(?: on)?)\s+(.+)',t,re.I)
    if wm:
        try:
            fields,spans=cv.extract(agent,wm[1]); day=fields['date']
            if not day or len(spans)!=1 or wm[1][:spans[0][0]].strip() or wm[1][spans[0][1]:].strip() or not re.search(r'\b\d{4}\b',wm[1]) or dt.date.fromisoformat(day)>agent.now().date():return None
            return upgrade.PROPERTIES[p]+': water heater installation',day
        except ValueError:return None
    ym=re.fullmatch(r'(?:(?:the )?house )?(?:was )?built in (\d{4})',t,re.I)
    if ym and 1600<=int(ym[1])<=agent.now().year:return upgrade.PROPERTIES[p]+': construction year',ym[1]
    return None


def clear(db,scope):
    with db:db.execute('DELETE FROM dialogue_163 WHERE scope=?',(scope,))


def put(db,scope,data):
    token=secrets.token_hex(3)
    with db:db.execute('INSERT OR REPLACE INTO dialogue_163 VALUES(?,?,?,?)',(scope,token,time.time()+TTL,json.dumps(data)))
    cv.pending_clear(db,scope)
    return token


def past(agent,plan):
    from dateutil.parser import isoparse
    value=plan.get('start') if plan['op'] in ('create_event','update_event') else plan.get('alarm_time')
    if value:
        now=dt.datetime.now(agent.ZONE) if cv.ANCHOR.get() is not None else agent.now()
        if isoparse(value)<now:raise ValueError('That date or time has already passed. Please choose a future time.')


def checked(agent,db,actions):
    if not 1<=len(actions)<=2 or any(a.get('action') not in WRITE for a in actions):raise ValueError('Please choose one supported change.')
    plans,reads=agent.build(actions)
    if reads or len(plans)!=len(actions):raise ValueError('Could not resolve the requested change.')
    for p in plans:
        import execution12
        execution12.validate(agent,p);past(agent,p)
        if p.get('title','').casefold().startswith('maintenance:') or db.execute('SELECT 1 FROM case_followup_162 WHERE reminder_id=?',(p.get('id'),)).fetchone():raise ValueError('Use the maintenance or service workflow for that managed reminder.')
        if p['op'] in ('update_event','delete_event') and db.execute('SELECT 1 FROM case_calendar_16 WHERE event_id=? AND calendar=?',(p.get('id'),p.get('calendar'))).fetchone():raise ValueError('That appointment belongs to a service case. Use the service workflow or review the case first.')
        for (raw,) in db.execute("SELECT plan FROM operations_12 WHERE state IN ('executing','uncertain')"):
            old=json.loads(raw)
            if old==p or (p.get('id') and old.get('id')==p['id'] and old.get('calendar')==p['calendar']):raise ValueError('An earlier change needs review. Check the native app before retrying.')
    return plans


def describe(agent,p):
    op=p['op']; title=p['title']; dest=p['calendar']
    if op in ('create_event','update_event'):
        from dateutil.parser import isoparse
        a=isoparse(p['start']).astimezone(agent.ZONE); b=isoparse(p['end']).astimezone(agent.ZONE)
        return f'{"Create event" if op=="create_event" else "Move event"}: {title} — {a:%Y-%m-%d} '+('all day' if p.get('all_day') else f'{agent.clock(a)}–{agent.clock(b)}')+(f'; repeats {p["recurrence"]}' if p.get('recurrence') else '')+f' [{dest}]'
    if op in ('add_task','reschedule_task'):
        from dateutil.parser import isoparse
        when=(p.get('date') or 'no due date')+(' at '+agent.clock(isoparse(p['alarm_time']).astimezone(agent.ZONE)) if p.get('alarm_time') else '')
        return f'{"Create reminder" if op=="add_task" else "Move reminder"}: {title} — {when} [{dest}]'
    if op=='rename_task':return f'Rename reminder {title} to {p["new_title"]} [{dest}]'
    return f'{op.replace("_"," ").capitalize()}: {title} [{dest}]'+(' — '+p.get('original_start','') if p.get('original_start') else '')


def offer(agent,db,scope,actions):
    if not authorized(agent,scope):return 'Household changes require an authorized chat. No changes made.'
    try:plans=checked(agent,db,actions)
    except Exception as e:return 'I understood the requested change, but '+str(e)+ ' No changes made.'
    token=put(db,scope,{'kind':'write','actions':actions,'plans':plans})
    return 'Here is how I understood your request:\n'+'\n'.join('• '+describe(agent,p) for p in plans)+f'\nReply Confirm change {token} to proceed, or cancel that request. No changes made yet.'


def holiday_day(name,year):
    name=re.sub(r"['’]",'',name.casefold())
    def nth(month,weekday,n):
        first=dt.date(year,month,1);return first+dt.timedelta(days=(weekday-first.weekday())%7+7*(n-1))
    if name=='mothers day':return nth(5,6,2)
    if name=='fathers day':return nth(6,6,3)
    if name.startswith('thanksgiving'):return nth(11,3,4)
    if name.startswith('christmas'):return dt.date(year,12,25)
    if name=='new years day':return dt.date(year,1,1)
    if name=='memorial day':
        last=dt.date(year,5,31);return last-dt.timedelta(days=last.weekday())
    if name=='labor day':return nth(9,0,1)
    return dt.date(year,7,4)


def holidays(agent,db,scope,text):
    if not cv.REMIND.match(text) or not HOLIDAY.search(text):return None
    if not authorized(agent,scope):return 'Household changes require an authorized chat. No changes made.'
    # Resolve only a clearly temporal holiday phrase, not a holiday in the activity title.
    m=re.search(r'\b(around|near|on|before|after|by|for)\s+('+HOL+r')(?:\s+and\s+('+HOL+r'))?(?:\s+(20\d{2}|next year|this year))?',text,re.I)
    if not m:return None
    if UNSURE.search(text) or re.search(r'\b(?:every|each|annual(?:ly)?|yearly|repeat|recurring)\b',text,re.I):return 'I can resolve the holiday, but please confirm whether this is a one-time reminder and which date you want. No changes made.'
    if len(list(HOLIDAY.finditer(text)))!=(2 if m[3] else 1):return 'Which holiday should determine the reminder date? No changes made.'
    today=agent.now().date(); timing=m[1].lower(); year=m[4]; names=[m[2]]+([m[3]] if m[3] else [])
    offset=-7 if timing in ('around','near','before') else 7 if timing=='after' else 0
    span_start=m.start()
    lead=re.search(r'\b('+DAYCOUNT+r') (days?|weeks?)\s+$',text[:span_start],re.I)
    if lead and timing in ('before','after'):
        offset=count(lead[1])*(7 if lead[2].lower().startswith('week') else 1)*(-1 if timing=='before' else 1);span_start=lead.start()
        if not 1<=abs(offset)<=365:return 'Please give a lead time within one year. No changes made.'
    elif re.search(r'\b(?:days?|weeks?|months?)\s+$',text[:span_start],re.I):return 'How far before or after the holiday should I remind you? No changes made.'
    actions=[];days=[]
    for name in names:
        y=int(year) if year and year.isdigit() else today.year+(year=='next year')
        day=holiday_day(name,y)
        if not year and day+dt.timedelta(days=offset)<today:day=holiday_day(name,y+1)
        due=day+dt.timedelta(days=offset);days.append((name,day,due))
        rewritten=text[:span_start]+due.isoformat()+text[m.end():]
        try:a=cv.plan(agent,rewritten)
        except ValueError as e:return str(e)+' No changes made.'
        if not a or a['action']!='add_task' or a.get('date')!=due.isoformat():return 'What should the reminder say, and which holiday date should it use? No changes made.'
        actions.append(a)
    prefix='; '.join(f'{name}: {day:%B %d, %Y}' for name,day,due in days)+'. '
    if offset:prefix+=f'I suggest {abs(offset)} days '+('before' if offset<0 else 'after')+' each holiday. '
    if len(actions)==1:return prefix+offer(agent,db,scope,actions)
    try:plans=checked(agent,db,actions)
    except Exception as e:return 'I understood the holiday reminder, but '+str(e)+' No changes made.'
    put(db,scope,{'kind':'choice','actions':actions,'plans':plans})
    return prefix+'Would you like one reminder before/for the first holiday, or one for each?\n'+'\n'.join(f'{i+1}. '+describe(agent,p) for i,p in enumerate(plans))+f'\nReply "one reminder" for #1 or "both reminders" for both (or cancel that request). No changes made yet.'


def pending(agent,db,scope,text):
    """Run before other routers; any unrelated turn retires the scoped proposal."""
    init(db)
    row=db.execute('SELECT token,expires,data FROM dialogue_163 WHERE scope=?',(scope,)).fetchone()
    low=text.strip().casefold().rstrip('.!?')
    confirm=re.fullmatch(r'confirm change ([a-f0-9]{6})',low)
    choice=re.fullmatch(r'(?:one|both)(?: reminders?)?',low)
    if not row:
        return 'No pending change to confirm. No changes made.' if confirm or re.fullmatch(r'(?:one|both) reminders?',low) else None
    token,expires,raw=row;data=json.loads(raw)
    if expires<time.time():
        clear(db,scope)
        return 'That request expired. Please restate it. No changes made.' if confirm or choice or (data['kind'] in ('clarify_time','choose_intent','fact_property') and re.match(r'^(?:(?:at|on) )?(?:\d|today|tomorrow|noon|midnight|'+cv.WEEK+r'|reminder|calendar|event|create it|look it up|yes|main residence|rental|home|primary residence)\b',low)) else None
    if low in ('cancel that request','never mind','nevermind','cancel','no'):
        clear(db,scope);return 'Canceled the proposed change. No changes made.'
    if data['kind'] in ('clarify_time','choose_intent','fact_property') and not confirm and not choice:
        if not authorized(agent,scope):return 'Household changes require an authorized chat. No changes made.'
        clear(db,scope)
        from intent164 import answer_time, answer_choice, answer_fact_property
        handler={'clarify_time':answer_time,'choose_intent':answer_choice,'fact_property':answer_fact_property}[data['kind']]
        return handler(agent,db,scope,data,text)
    if data['kind'] in ('clarify_time','choose_intent','fact_property'):return 'Please answer the pending clarification first. No changes made.'
    if not (confirm or choice and data['kind']=='choice'):
        clear(db,scope);return None
    if not authorized(agent,scope):return 'Household changes require an authorized chat. No changes made.'
    if confirm and (confirm[1]!=token or data['kind']=='choice'):return 'That confirmation does not match the current request. No changes made.'
    clear(db,scope) # consume before any side effect; never replay after interruption
    if data['kind']=='fact':
        import household
        if 'prior' in data:
            from intent164 import fact_state
            if fact_state(db,data['title'])!=data['prior']:return 'That saved fact changed since the preview. Please review it again. No changes made.'
        return household.store_fact(agent,db,scope,data['title'],data['value'])
    actions=data['actions'];plans=data['plans']
    if choice and low.startswith('one'):actions=actions[:1];plans=plans[:1]
    try:
        if checked(agent,db,actions)!=plans:raise ValueError('The target or date changed since the preview. Please restate the request.')
    except Exception as e:return str(e)+' No changes made.'
    if data.get('review17') and agent.conflict_names(plans[0]):
        return 'The slot is busy or availability has changed. No changes made.'
    return agent.apply_actions(db,scope,actions,text,expected=plans)


DAYCOUNT=r'(?:\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten|twelve|a|an)'
COUNTS={**cv.NUM,'seven':7,'eight':8,'nine':9,'twelve':12}

def count(s):return int(s) if s.isdigit() else COUNTS[s.lower()]

def approximate(agent,db,scope,text):
    """Resolve relative date phrases and offer explicit dates for approximate reminders."""
    if not cv.REMIND.match(text) or not authorized(agent,scope):return None
    if UNSURE.search(text) or re.search(r'\b(?:every|each|repeat|recurring)\b',text,re.I):return None
    today=agent.now().date()
    from dateutil.relativedelta import relativedelta
    patterns=[r'\bin ('+DAYCOUNT+r') (days?|weeks?|months?)\b',r'\b('+DAYCOUNT+r') (days?|weeks?|months?) from now\b']
    m=next((m for pattern in patterns if (m:=re.search(pattern,text,re.I))),None)
    if m:
        n=count(m[1]);unit=m[2].lower().rstrip('s')+'s'
        if not 1<=n<=365:return 'Please choose a future date within the supported relative range. No changes made.'
        due=today+relativedelta(**{unit:n}); replacement=due.isoformat(); reason='I resolved the relative date to '+replacement+'. '
    else:
        m=re.search(r"\b(?:sometime\s+)?(?:next week|next month|this weekend|next weekend)(?![\w’'])",text,re.I)
        if m:
            phrase=m[0].lower()
            if 'next month' in phrase:due=today.replace(day=1)+relativedelta(months=1)
            elif 'next week' in phrase:due=today+dt.timedelta(days=7-today.weekday())
            else:
                due=today+dt.timedelta(days=(5-today.weekday())%7+(7 if 'next weekend' in phrase else 0))
                if today.weekday()==6 and 'this weekend' in phrase:due=today
            replacement=due.isoformat();reason='I suggest '+replacement+' for that approximate date. '
        else:
            m=re.search(r'\b(today|tomorrow|(?:this |next )?(?:'+cv.WEEK+r'))\s+(morning|afternoon|evening|night)\b',text,re.I)
            if not m:return None
            try:due=dt.date.fromisoformat(cv.extract(agent,m[1])[0]['date'])
            except ValueError:return 'Which day should I use? No changes made.'
            hour={'morning':'9 AM','afternoon':'1 PM','evening':'6 PM','night':'8 PM'}[m[2].lower()]
            replacement=due.isoformat()+' at '+hour;reason='I suggest '+due.isoformat()+' at '+hour+'. '
    try:a=cv.plan(agent,text[:m.start()]+replacement+text[m.end():])
    except ValueError as e:return str(e)+' No changes made.'
    if not a or a['action']!='add_task' or a.get('date')!=due.isoformat():return 'I understood the reminder but need the exact date and activity. No changes made.'
    return reason+offer(agent,db,scope,[a])


def shift(agent,db,scope,text):
    m=re.fullmatch(r'(?:push|move|postpone|reschedule) (?:it|that) (back|later|forward|earlier)(?: by)? ('+DAYCOUNT+r') (days?|weeks?|months?)\s*[.!?]?',text,re.I)
    if not m:return None
    if not authorized(agent,scope):return 'Household changes require an authorized chat. No changes made.'
    row=db.execute('SELECT data,ts FROM context_v2 WHERE scope=?',(scope,)).fetchone()
    prev=json.loads(row[0]).get('last_successful_action',{}) if row and time.time()-row[1]<600 else {}
    if prev.get('op') not in ('create_event','update_event','add_task','reschedule_task') or not prev.get('id'):return 'Which event or reminder should I move? No changes made.'
    from dateutil.relativedelta import relativedelta
    from dateutil.parser import isoparse
    n=count(m[2]);unit=m[3].lower().rstrip('s')+'s'
    if not 1<=n<=365:return 'Please specify a smaller date shift. No changes made.'
    if m[1].lower()=='forward':return 'Do you mean earlier or later? No changes made.'
    delta=relativedelta(**{unit:n*(-1 if m[1].lower()=='earlier' else 1)})
    if prev['op'] in ('create_event','update_event'):
        start=isoparse(prev['start']).astimezone(agent.ZONE);due=start.date()+delta
        a=cv.action(agent,'update_event',title=prev['title'],date=due.isoformat(),_target_id=prev['id'],_target_calendar=prev['calendar'],_original_start=prev['start'])
    else:
        if not prev.get('date'):return 'That reminder has no due date. What date should I use? No changes made.'
        try:item=agent.apple('task_state',calendar=prev['calendar'],id=prev['id'])
        except Exception:return 'I couldn’t verify the referenced reminder. No changes made.'
        if item.get('completed') or item.get('date')!=prev['date'] or item.get('title')!=prev['title']:return 'That reminder changed. Which reminder and new date did you mean? No changes made.'
        due=dt.date.fromisoformat(prev['date'])+delta
        # Use last verified alarm; if available, require current alarm to agree.
        if item.get('alarm_time') and item.get('alarm_time')!=prev.get('alarm_time'):return 'The reminder alarm changed. Please specify the new time. No changes made.'
        clock=isoparse(prev['alarm_time']).astimezone(agent.ZONE).strftime('%H:%M') if prev.get('alarm_time') else None
        a=cv.action(agent,'reschedule_task',title=prev['title'],date=due.isoformat(),time=clock,_target_id=prev['id'])
    return offer(agent,db,scope,[a])
