"""Household 1.1 additions. Explicit, bounded tools; never execute model-generated code."""
import datetime as dt, json, re, hashlib, pathlib, sqlite3, shutil, subprocess, os, time, secrets, csv, decimal, urllib.request, logging
import household as h
PROPERTIES={'home':'Main residence','rental':'Rental property','shared':'Shared'}

def init(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS property_context_11(scope TEXT PRIMARY KEY, property TEXT, stamp REAL);
    CREATE TABLE IF NOT EXISTS property_records_11(kind TEXT, item TEXT, property TEXT NOT NULL, PRIMARY KEY(kind,item));
    CREATE TABLE IF NOT EXISTS proposals_11(id INTEGER PRIMARY KEY, mail_id INTEGER, fingerprint TEXT UNIQUE, data TEXT, state TEXT DEFAULT 'review', item_id TEXT, calendar TEXT);
    CREATE TABLE IF NOT EXISTS mail_context_11(scope TEXT PRIMARY KEY, mail_id INTEGER, stamp REAL);
    CREATE TABLE IF NOT EXISTS buttons_11(token TEXT PRIMARY KEY, chat TEXT, sender TEXT, task_id TEXT, action TEXT, expires REAL, used INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS health_11(name TEXT PRIMARY KEY, state TEXT, stamp REAL, alerted TEXT);
    CREATE TABLE IF NOT EXISTS attachment_11(mail_id INTEGER, part TEXT, name TEXT, state TEXT, PRIMARY KEY(mail_id,part));
    CREATE TABLE IF NOT EXISTS uploads_11(id TEXT PRIMARY KEY,filename TEXT,property TEXT,state TEXT);
    CREATE TABLE IF NOT EXISTS doc_category_11(id INTEGER PRIMARY KEY,category TEXT);''')
    db.commit()

def prop(text):
    rental=bool(re.search(r'\b(rental(?: property)?|rental house)\b',text,re.I)); home=bool(re.search(r'\b(main residence|primary residence|primary home|main house|our house|home property|(?:at|for) (?:our )?home)\b',text,re.I))
    both=bool(re.search(r'\b(?:both|all|our two|the two)\s+(?:properties|houses|homes)\b',text,re.I))
    return 'both' if both or rental and home else 'rental' if rental else 'home' if home else 'shared' if re.search(r'\bshared\b',text,re.I) else None

def selected(db,scope,text):
    p=prop(text)
    if p: return p
    row=db.execute('SELECT property,stamp FROM property_context_11 WHERE scope=?',(scope,)).fetchone()
    return row[0] if row and time.time()-row[1]<600 else None

def setprop(db,scope,p):
    with db: db.execute('INSERT OR REPLACE INTO property_context_11 VALUES(?,?,?)',(scope,p,time.time()))

def property_chat(agent,db,scope,text):
    p=prop(text); low=text.lower().strip(' .?!')
    if low in ('rental','rental property','main residence','primary residence','shared','home'):
        p=p or 'home'; setprop(db,scope,p); return f'Using {PROPERTIES[p]} for the next property-related requests. What would you like to know or change?'
    if re.fullmatch(r'(?:what|which) properties (?:do we have|are there)|(?:show|list)(?: me)? (?:our |the )?properties',low): return 'Main residence and rental property. You can specify either in your request.'
    return None

def property_intent(agent,db,scope,text,a):
    p=selected(db,scope,text); title=(a.get('title') or '').strip()
    if p=='both': return {**a,'action':'other'}
    # Prefix is part of the native reminder title and DB key, so old IDs and records survive.
    if p in PROPERTIES and title and a['action'] in ('fact_save','maintenance_setup','maintenance_done'):
        title=re.sub(r'^(?:main residence|rental property|shared)\s*[:–-]\s*','',title,flags=re.I)
        for phrase in ('rental property','main residence','primary residence'):
            title=re.sub(r'\b(?:at |for |in |of )?(?:the |our )?'+phrase+r'\b','',title,flags=re.I).strip(' :-')
        a['title']=PROPERTIES[p]+': '+title
        setprop(db,scope,p)
    return a

def scoped_rows(db,scope,text,rows):
    p=selected(db,scope,text)
    if p=='both': return [r for r in rows if r[1].startswith(('Main residence: ','Rental property: '))]
    if p not in PROPERTIES: return rows
    if p=='shared': return [r for r in rows if not any(r[1].startswith(v+': ') for v in ('Main residence','Rental property'))]
    return [r for r in rows if r[1].startswith(PROPERTIES[p]+': ')]

def exact_or_scoped(query,rows):
    # Require exact normalized match for duplicate schedule detection.
    return [r for r in rows if h.normalize(query)==h.normalize(r[1])]

# Conservative second boundary: untrusted email may suggest household calendar
# or task items, but never transactions, credential handling or assistant control.
# This is defense in depth, not a general-purpose injection detector.
def private(scope): return scope=='terminal' or scope.startswith('web:')

def search_availability(agent,text):
    low=text.casefold(); daymatch=re.search(r'\b(today|tomorrow|(?:(?:next|this) )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|\d{4}-\d{2}-\d{2}|this weekend|next week|this week)\b',low)
    if not daymatch: return 'Which day or week should I check?'
    value=daymatch[0]; today=agent.now().date(); n=1
    if value=='this weekend': day=today+dt.timedelta(days=(5-today.weekday())%7); n=2
    elif value=='next week': day=today+dt.timedelta(days=7-today.weekday());n=7
    elif value=='this week': day=today;n=7-today.weekday()
    else: day=agent.calendar_date(value)
    m=re.search(r'\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|half an?)\s*[-–—]?\s*(hours?|minutes?|hrs?|mins?)\b',low); minimum=30
    if m: minimum=int((int(m[1]) if m[1].isdigit() else dict(zip('one two three four five six seven eight nine ten eleven twelve'.split(),range(1,13))).get(m[1],.5))*(60 if m[2].startswith('h') else 1))
    if not 1<=minimum<=720: return 'Please specify a duration under 12 hours.'
    start=dt.datetime.combine(day,dt.time(),agent.ZONE); end=start+dt.timedelta(days=n); items,failed=h.read_events(agent,start,end)
    if failed: return 'Could not check all selected calendars. No availability assumed.'
    lines=[]
    for i in range(n):
        d=day+dt.timedelta(days=i); a=dt.datetime.combine(d,dt.time(8),agent.ZONE); b=dt.datetime.combine(d,dt.time(20),agent.ZONE)
        if 'morning' in low: b=dt.datetime.combine(d,dt.time(12),agent.ZONE)
        elif 'afternoon' in low: a=dt.datetime.combine(d,dt.time(12),agent.ZONE);b=dt.datetime.combine(d,dt.time(17),agent.ZONE)
        if d==today: a=max(a,agent.now().replace(second=0,microsecond=0))
        if a>=b: continue
        cursor=a
        for x in sorted(items,key=lambda x:x['start']):
            s=max(a,dt.datetime.fromisoformat(x['start']).astimezone(agent.ZONE)); e=min(b,dt.datetime.fromisoformat(x['end']).astimezone(agent.ZONE))
            if e<=a or s>=b or e<=s: continue
            if s-cursor>=dt.timedelta(minutes=minimum): lines.append(f'{d:%a %b %d}: {agent.clock(cursor)}–{agent.clock(s)}')
            cursor=max(cursor,e)
        if b-cursor>=dt.timedelta(minutes=minimum): lines.append(f'{d:%a %b %d}: {agent.clock(cursor)}–{agent.clock(b)}')
    return 'Open across selected calendars (local time, at least '+str(minimum)+' minutes):\n'+('\n'.join(lines[:25]) or 'No matching openings.')

def route(agent,db,scope,text):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='mail_context_11'").fetchone(): return None
    low=text.casefold().strip(' .?!')
    if (r:=property_chat(agent,db,scope,text)) is not None:return r
    if re.search(r'\b(?:free|available|availability|open slots?)\b',low) and re.match(r'^(?:when|are|am|is|find|show|do|what)',low): return search_availability(agent,text)
    return None
