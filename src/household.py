"""Local household extensions. No arbitrary execution or external financial tools."""
import calendar, datetime as dt, json, re, time, sqlite3, logging
from dateutil.relativedelta import relativedelta

HELP = '''🏠 Household Assistant — QuickStart
Just ask naturally. In iMessage, start with @home.

📅 Calendar: What's on our calendar tomorrow? Schedule dinner Friday at 6 PM. Move it to 7 PM.
📋 Reminders: Remind me to call the plumber tomorrow at 9 AM. Show our reminders. Mark it complete.
🔧 Maintenance: Replace HVAC filters every 3 months. I replaced the HVAC filters today.
🏡 Property: Show property assets. Show maintenance recommendations. Show service cases. Show service history.
🧠 Memory: Remember the filter size is 20x25x1. What size filters do we use?
📬 Email: Find emails about the dishwasher. What did the plumber quote us? (read only)
🗓️ Planning: Show our week ahead. When are we free tomorrow?

Clear calendar/task changes happen automatically. Say undo that for supported changes. Private documents and finances stay in the local dashboard.'''

def quickstart(text):
    t=' '.join(text.casefold().strip(' .?!').split())
    t=re.sub(r'^@home\s+','',t); t=re.sub(r'^(?:please|hey|hi)\s+|\s+please$','',t)
    return bool(re.fullmatch(r'help(?: me| menu)?|/start|/help|commands|menu|guide|quick[ -]?start(?: guide)?|capabilities|(?:show me )?what can you (?:do|help (?:me |us )?with)(?: for (?:me|us))?|what do you do|how can you help(?: me| us)?|how (?:does this work|do you work|do i use (?:this|you|the assistant))|getting started|instructions',t))

def init(db):
    db.executescript('''
    CREATE TABLE IF NOT EXISTS facts_10(id INTEGER PRIMARY KEY, key TEXT COLLATE NOCASE UNIQUE, value TEXT, actor TEXT, updated TEXT);
    CREATE TABLE IF NOT EXISTS maintenance_10(id INTEGER PRIMARY KEY,title TEXT COLLATE NOCASE UNIQUE,interval_n INTEGER,unit TEXT,last_done TEXT,next_due TEXT,reminder_id TEXT, state TEXT);
    CREATE TABLE IF NOT EXISTS maintenance_history_10(id INTEGER PRIMARY KEY, asset INTEGER, completed TEXT, actor TEXT);
    CREATE TABLE IF NOT EXISTS delivery_10(key TEXT PRIMARY KEY,state TEXT);
    CREATE TABLE IF NOT EXISTS channel_queue_10(id INTEGER PRIMARY KEY AUTOINCREMENT,channel TEXT,external_id TEXT,scope TEXT,destination TEXT,body TEXT,state TEXT,reply TEXT,created REAL,UNIQUE(channel,external_id));
    CREATE TABLE IF NOT EXISTS meta_10(key TEXT PRIMARY KEY,value TEXT);
    CREATE TABLE IF NOT EXISTS mail_10(id INTEGER PRIMARY KEY, gmail_id TEXT UNIQUE, thread_id TEXT, subject TEXT, sender TEXT, received TEXT, body TEXT, state TEXT DEFAULT 'new', proposal TEXT, event_id TEXT);
    CREATE TABLE IF NOT EXISTS mail_actions_10(id INTEGER PRIMARY KEY, mail_id INTEGER, kind TEXT, state TEXT, item_id TEXT);
    CREATE TABLE IF NOT EXISTS local_documents_10(id INTEGER PRIMARY KEY, filename TEXT, sha TEXT UNIQUE, body TEXT, path TEXT);
    CREATE TABLE IF NOT EXISTS finance_10(id INTEGER PRIMARY KEY, source TEXT, row_key TEXT UNIQUE, day TEXT, description TEXT, cents INTEGER, category TEXT);
    '''); db.commit()
    import upgrade; upgrade.init(db)
    import records12; records12.init(db); db.commit()
    import property16; property16.init(db)

def enqueue(db,channel,external,scope,dest,body):
    return db.execute('INSERT OR IGNORE INTO channel_queue_10(channel,external_id,scope,destination,body,state,created) VALUES(?,?,?,?,?,\'queued\',?)',(channel,str(external),scope,str(dest),body,time.time())).rowcount

def meta(db,key,default=None):
    row=db.execute('SELECT value FROM meta_10 WHERE key=?',(key,)).fetchone(); return row[0] if row else default

def setmeta(db,key,value):
    db.execute('INSERT INTO meta_10 VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(key,str(value)))

def normalize(s): return ' '.join(re.findall(r'[\w]+',s.casefold()))
def words(s): return set(normalize(s).split())-set('a an the is are our my we you do what how when where did does of for to it use have size was which tell me about'.split())
def match_rows(query,rows,index=1):
    target=normalize(query); exact=[r for r in rows if normalize(r[index])==target]
    if exact: return exact
    w=words(query); scored=[(len(w & words(r[index])),r) for r in rows]; best=max((x[0] for x in scored),default=0)
    return [r for n,r in scored if n==best and n>0]

def next_date(day,n,unit):
    if not 1<=n<=365: raise ValueError('Use an interval between 1 and 365.')
    if unit not in ('days','weeks','months','years'): raise ValueError('Use days, weeks, months or years.')
    return day+relativedelta(**{unit:n})

def model_json(agent,prompt,data,props,timeout=50):
    import urllib.request
    schema={'type':'object','properties':props,'required':list(props),'additionalProperties':False}
    payload={'model':agent.CFG['model'],'messages':[{'role':'system','content':prompt},{'role':'user','content':json.dumps(data,ensure_ascii=False)}],'format':schema,'stream':False,'options':{'temperature':0,'num_ctx':2048,'num_predict':320},'keep_alive':'30s'}
    import inference13
    out=inference13.chat(payload,timeout)
    if set(out)!=set(props): raise ValueError('Invalid extraction')
    for k,v in out.items():
        typ=props[k]['type']; typs=typ if isinstance(typ,list) else [typ]
        if not any((t=='null' and v is None) or (t=='string' and isinstance(v,str)) or (t=='integer' and type(v) is int) for t in typs): raise ValueError('Invalid field')
        if 'enum' in props[k] and v not in props[k]['enum']: raise ValueError('Invalid option')
        if isinstance(v,str) and len(v)>500: raise ValueError('Field too long')
    return out

STR={'type':['string','null']}

def extended_intent(agent,msg):
    # Gated on explicit domain cues; never let external content choose an operation.
    return model_json(agent,'Classify one household request. Only save facts if explicitly asked to remember, save, or correct them; retrieve facts for questions. Maintenance is an explicit repeating chore or recording completion of a tracked maintenance item. Do not invent keys or dates. For maintenance_setup title is the task, interval is a positive integer, unit is days/weeks/months/years, date is the next due date (relative wording allowed). For maintenance_done date is actual completion, null means today. For fact_save title is a short searchable key, value is the stated fact. For fact_search title is search words. If unsupported use other. All unused fields null.',{'request':msg,'today':agent.now().date().isoformat()},{'action':{'type':'string','enum':['fact_save','fact_search','maintenance_setup','maintenance_done','maintenance_list','other']},'title':STR,'value':STR,'interval':{'type':['integer','null']},'unit':STR,'date':STR})

def maintenance_reminder(agent,db,ident,title,due):
    # Write journal state before Apple operation. A failed/interrupted write requires human review.
    with db: db.execute("UPDATE maintenance_10 SET state='writing' WHERE id=?",(ident,))
    try:
        result=agent.apple('add_task',calendar=agent.CFG['reminders'],title='Maintenance: '+title,date=due,alarm_time=agent.start(due,'09:00'))
        if result.get('ok') is not True or not result.get('id'): raise ValueError('No reminder acknowledgement')
    except Exception:
        with db: db.execute("UPDATE maintenance_10 SET state='uncertain' WHERE id=?",(ident,))
        return False
    with db: db.execute("UPDATE maintenance_10 SET reminder_id=?,state='active' WHERE id=?",(result['id'],ident))
    return True

def maintenance_done(agent,db,scope,row,day,manual=False,details=None):
    ident,title,n,unit,last,due,rid,state=row
    if state!='active': return 'This maintenance record needs review before another reminder can be created.'
    if last and day.isoformat()<=last: return 'That completion is already recorded or predates the last service.'
    nextdue=next_date(day,n,unit).isoformat()
    # Verify old reminder before marking complete, and never automatically retry uncertain writes.
    with db:
        claimed=db.execute("UPDATE maintenance_10 SET state='completing' WHERE id=? AND state='active' AND reminder_id=? AND last_done IS ? AND NOT EXISTS (SELECT 1 FROM visit_plans_162 l JOIN visit_group_162 g ON g.visit=l.visit WHERE l.plan=maintenance_10.id AND g.state!='complete' AND l.visit IS NOT ?)",(ident,rid,last,(details or {}).get('group'))).rowcount
    if not claimed: return 'The maintenance record has changed; please check its current status.'
    try:
        if not manual:
            item=agent.apple('task_state',calendar=agent.CFG['reminders'],id=rid)
            if item.get('title')!='Maintenance: '+title or item.get('date')!=due:raise ValueError('Original reminder does not match the maintenance record')
            if not item.get('completed'):
                result=agent.apple('complete_task',calendar=agent.CFG['reminders'],id=rid,title=item['title'],original_date=item.get('date'))
                if result.get('ok') is not True: raise ValueError('Completion not acknowledged')
        with db:
            history_id=db.execute('INSERT INTO maintenance_history_10(asset,completed,actor) VALUES(?,?,?)',(ident,day.isoformat(),scope)).lastrowid
            if details:
                import property16; property16.record_details(db,history_id,scope,details)
            db.execute("UPDATE maintenance_10 SET last_done=?,next_due=?,state='writing' WHERE id=?",(day.isoformat(),nextdue,ident))
    except Exception:
        with db: db.execute("UPDATE maintenance_10 SET state='uncertain' WHERE id=?",(ident,))
        return 'I couldn’t verify the previous reminder. Please check Reminders before retrying.'
    ok=maintenance_reminder(agent,db,ident,title,nextdue)
    return f'Recorded {title} on {day:%b %d}. '+(f'Next reminder: {nextdue} at 9 AM.' if ok else 'The next reminder could not be verified. Check the activity log.')

def store_fact(agent,db,scope,title,value):
    import records12, dialogue163
    title=title.strip();value=value.strip()
    if not title or not value or len(title)>250 or len(value)>500 or dialogue163.SECRET.search(title+' '+value):return 'Please don’t save credentials or account numbers in household memory.'
    with db:
        records12.init(db)
        existing=db.execute("SELECT f.id,m.visibility FROM facts_10 f LEFT JOIN record_meta_12 m ON m.kind='fact' AND m.item=f.id WHERE f.key=?",(title,)).fetchone()
        if existing and existing[1]=='private' and not records12.private(scope):return 'That record is restricted to private chat.'
        db.execute('INSERT INTO facts_10(key,value,actor,updated) VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,actor=excluded.actor,updated=excluded.updated',(title,value,scope,agent.now().isoformat()))
        records12.put(db,'fact',db.execute('SELECT id FROM facts_10 WHERE key=?',(title,)).fetchone()[0],title,scope)
    return f'Saved {title}: {value}.'

def extended(agent,db,scope,msg,*,semantic=True):
    t=msg.strip(); low=t.casefold(); private=scope.startswith('web:') or scope=='terminal'
    if quickstart(t): return HELP+'\nProperty: Main residence or rental property. Email: search household Gmail. Telegram: Show due reminders. Ask for system health.'
    import upgrade, records12, intent13
    result=upgrade.route(agent,db,scope,t)
    if result is not None: return result
    if re.fullmatch(r'(?:show (?:me )?(?:our |the )?|what(?:’s|\x27s| is) (?:on )?(?:our |the )?)?(?:week ahead|weekly briefing|weekly summary|upcoming week)[?.!]*',low): return briefing(agent,db)
    if re.search(r'\b(?:finances?|financial|spending|bank statement|credit card statement|documents?|receipts?)\b',low) and re.match(r'^(?:show|search|find|what|how much|list|summarize|read|open|look)',low):
        if not private: return 'That information is private. Open the local household dashboard to view it.'
        return private_query(db,t)
    if agent.CFG.get('gmail',{}).get('mode')!='live_search' and re.search(r'\b(?:email|inbox|mail)\b',low):
        return 'Email is disabled in this demo.'
    if re.search(r'\b(?:free|available|availability)\b',low) and re.match(r'^(?:when|are|am|is|find|show|do)',low): return availability(agent,t)
    fact_save=bool(re.match(r'^(?:please )?(?:remember|save (?:this|that)|note that|update (?:our |the )?memory)',low)) and not re.match(r'^remember to\b',low)
    maint=bool(re.search(r'\b(?:maintenance|filter|filters|gutter|gutters|smoke detector|oil change|dryer vent|service)\b',low) and re.search(r'\b(?:every|each|recurring|replaced|changed|finished|completed|done|maintenance|last)\b',low))
    if (forget:=re.fullmatch(r'(?:forget|remove from memory|delete saved fact) (.+?)[.!?]*',t,re.I)):
        hits=match_rows(forget[1],upgrade.scoped_rows(db,scope,t,records12.visible_facts(db,scope,'id,key')))
        if len(hits)!=1: return 'Which saved fact should I remove? Show memory to see the keys.'
        with db:
            db.execute('DELETE FROM facts_10 WHERE id=?',(hits[0][0],))
            db.execute("DELETE FROM record_meta_12 WHERE kind='fact' AND item=?",(hits[0][0],))
        return 'Removed '+hits[0][1]+' from household memory.'
    if re.fullmatch(r'(?:show|list)(?: me)? (?:our |the )?(?:memory|household knowledge|saved facts)[.!?]*',low):
        rows=records12.visible_facts(db,scope,'key,value')[:20]; return '\n'.join(k+': '+v for k,v in rows) or 'No household facts saved yet.'
    if re.fullmatch(r'(?:show|list)(?: me)? (?:our |the )?maintenance(?: schedule| reminders)?[.!?]*',low):
        rows=db.execute('SELECT title,next_due,state FROM maintenance_10 ORDER BY next_due').fetchall(); return '\n'.join(f'• {a}: {b}'+(' (needs review)' if c!='active' else '') for a,b,c in rows) or 'No maintenance schedules yet.'
    completion=intent13.complete(agent,db,scope,t)
    if completion is not None: return completion
    if intent13.is_read(t): return intent13.route_read(agent,db,scope,t,semantic=semantic)
    if not maint and re.search(r'\b(?:replaced|changed|finished|completed|done)\b',low):
        maint=bool(match_rows(t,db.execute('SELECT id,title FROM maintenance_10').fetchall()))
    if not (fact_save or maint): return None
    # Runtime generic facts and unclear completion reports use the unified router.
    # The legacy extraction path is retained only for explicit recurring maintenance,
    # whose checked recurrence/execution is separate from ordinary reminders.
    if not semantic and (fact_save or not re.search(r'\b(?:every|each|recurring)\b',low)):return None
    try: a=extended_intent(agent,t)
    except Exception: return 'I couldn’t understand that household record. Try giving the item and the exact details.'
    if upgrade.prop(t)=='both': return 'Which property should I update first: main residence or rental property?'
    a=upgrade.property_intent(agent,db,scope,t,a)
    op=a['action']; title=(a['title'] or '').strip()
    if op=='fact_save' and fact_save and title and a['value']:
        # Never store secrets in shared memory.
        if re.search(r'\b(password|passcode|secret|api key|social security|ssn|account number|routing number|pin)\b',t,re.I): return 'Please don’t save credentials or account numbers in household memory.'
        if not (words(title)&words(t)): return 'What should I call that household fact?'
        if not __import__('dialogue163').grounded(a['value'],t): return 'Please state the exact fact you want saved; I could not verify its value in your message.'
        return store_fact(agent,db,scope,title,a['value'])
    if op=='maintenance_setup' and maint and re.search(r'\b(?:every|each|recurring)\b',low) and title:
        import conversation12 as cv
        m=re.search(r'\b(?:every|each)\s+(?:(\d+|one|two|three|four|five|six|twelve|a|an)\s+)?(day|week|month|year)s?\b',t,re.I)
        if not m: return 'Please specify a maintenance interval, such as every 3 months.'
        n=m[1] or 'one'; a['interval']=int(n) if n.isdigit() else {**cv.NUM,'twelve':12}[n.lower()];a['unit']=m[2].lower()+'s'
        if not 1<=a['interval']<=365: return 'Invalid maintenance interval.'
        if upgrade.exact_or_scoped(title,db.execute('SELECT id,title FROM maintenance_10').fetchall()): return 'A similar maintenance schedule already exists. Show maintenance to check it.'
        try:
            temporal,_=cv.extract(agent,t)
            due=dt.date.fromisoformat(temporal['date']) if temporal['date'] else next_date(agent.now().date(),a['interval'],a['unit'])
            next_date(due,a['interval'],a['unit'])
        except ValueError as e: return str(e)
        with db:
            ident=db.execute("INSERT INTO maintenance_10(title,interval_n,unit,next_due,state) VALUES(?,?,?,?, 'writing')",(title,a['interval'],a['unit'],due.isoformat())).lastrowid
            records12.put(db,'maintenance',ident,title,scope)
        ok=maintenance_reminder(agent,db,ident,title,due.isoformat())
        return f'Tracking {title} every {a["interval"]} {a["unit"]}. '+(f'First reminder: {due:%b %d, %Y} at 9 AM.' if ok else 'The Apple reminder could not be verified. Please check Reminders.')
    if op=='maintenance_done': return 'Tell me which maintenance item you completed, at which property, and when. No changes made.'
    return (None if semantic else 'Which household fact or recurring maintenance item should I record? No changes made.') if op=='other' else 'I need a little more detail to update that safely.'

def read_events(agent,first,last):
    items=[]; failures=[]
    for cal in dict.fromkeys([agent.CFG['calendar']]+agent.CFG.get('read_calendars',[])):
        try:
            for x in agent.apple('events',calendar=cal,start=first.isoformat(),end=last.isoformat())['items']: items.append({**x,'calendar':cal})
        except Exception: failures.append(cal)
    # Do not conflate coincident but distinct events.
    items=list({(x['calendar'],x['id'],x['start']):x for x in items}.values()); items.sort(key=lambda x:x['start'])
    return items,failures

def briefing(agent,db,weekly=True,rolling=False,first=None,days=None):
    day=agent.now().date()
    if first is None:
        first=day+dt.timedelta(days=1) if weekly and day.weekday()==6 and not rolling else day
    a=dt.datetime.combine(first,dt.time(),agent.ZONE); b=a+dt.timedelta(days=days or (7 if weekly else 1))
    events,failed=read_events(agent,a,b)
    lines=['🏠 Your week ahead' if weekly else '🏠 Today’s household check-in',f'{a:%b %d}–{(b-dt.timedelta(days=1)):%b %d}','Calendar:']
    lines.extend(f'• {dt.datetime.fromisoformat(x["start"]).astimezone(agent.ZONE):%a %b %d} '+('all day' if x.get('all_day') else agent.clock(dt.datetime.fromisoformat(x['start']).astimezone(agent.ZONE)))+' — '+x['title'] for x in events[:20])
    if not events: lines.append('No events found.' if not failed else 'Calendar unavailable.')
    if failed: lines.append('Could not check: '+', '.join(failed))
    try:
        tasks=agent.apple('tasks',calendar=agent.CFG['reminders'])['items']; due=[x for x in tasks if x.get('date') and x['date']<b.date().isoformat()]; undated=[x for x in tasks if not x.get('date')]
        lines.append('Reminders:'); lines.extend('• '+x['title']+(' — due '+x['date'] if x.get('date') else '') for x in (due+undated)[:15]);
        if not due and not undated: lines.append('Nothing due this period.')
    except Exception: lines.append('Reminders unavailable.')
    pending=db.execute("SELECT count(*) FROM mail_10 WHERE state IN ('new','review','uncertain')").fetchone()[0]
    if pending and agent.CFG.get('gmail',{}).get('mode')!='live_search': lines.append(f'Inbox: {pending} email updates to review.')
    import property16
    extra=property16.briefing(agent,db)
    if extra:lines.append(extra)
    return '\n'.join(lines)

def availability(agent,text):
    m=re.search(r'\b(today|tomorrow|(?:(?:next|this) )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|\d{4}-\d{2}-\d{2})\b',text,re.I)
    if not m: return 'Which day should I check for free time?'
    day=agent.calendar_date(m[0]); start=dt.datetime.combine(day,dt.time(8),agent.ZONE); end=dt.datetime.combine(day,dt.time(20),agent.ZONE)
    items,fail=read_events(agent,start,end)
    if fail: return 'I couldn’t check all selected calendars. Please check Calendar directly.'
    cursor=start; gaps=[]
    for x in sorted(items,key=lambda x:x['start']):
        a=max(start,dt.datetime.fromisoformat(x['start']).astimezone(agent.ZONE)); b=min(end,dt.datetime.fromisoformat(x['end']).astimezone(agent.ZONE))
        if a>cursor and a-cursor>=dt.timedelta(minutes=30): gaps.append((cursor,a))
        cursor=max(cursor,b)
    if end-cursor>=dt.timedelta(minutes=30): gaps.append((cursor,end))
    return f'Open on selected calendars {day:%a %b %d} (8 AM–8 PM):\n'+ ('\n'.join(f'• {agent.clock(a)}–{agent.clock(b)}' for a,b in gaps) or 'No open blocks of 30 minutes or more.')

def private_query(db,text):
    if re.search(r'\b(?:finance|finances|financial|spending|bank statement|credit card statement)\b',text,re.I):
        rows=db.execute('SELECT substr(day,1,7),category,sum(cents) FROM finance_10 GROUP BY 1,2 ORDER BY 1 DESC,2 LIMIT 30').fetchall()
        return '\n'.join(f'{m} · {c}: ${v/100:,.2f}' for m,c,v in rows) or 'No financial CSVs imported yet.'
    rows=db.execute('SELECT id,filename,body FROM local_documents_10').fetchall(); w=words(text)-{'search','document','documents','receipt','receipts','find','show','list','open','read'}
    matches=[r for r in rows if not w or w & words(r[1]+' '+r[2])]
    return '\n\n'.join(f'{r[1]}\n{r[2][:600]}' for r in matches[:5]) or 'No matching local documents.'
