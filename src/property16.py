"""Property management release candidate. Shared household records; no external writes except existing Apple boundary.
All mutating requests are explicit, deterministic, and scoped to stable IDs. No email content is executable.
"""
import datetime as dt
import decimal
import re
import sqlite3
import json
import time
import urllib.request
import urllib.parse
import math
import secrets
from email.utils import parseaddr
import logging
import household as h
import records12

LABELS={'home':'Main residence','rental':'Rental property'}
CPSC='https://www.cpsc.gov/Newsroom/News-Releases/2026/Keep-Warm-and-Safe-This-Winter-Tips-for-Using-Generators-Furnaces-and-Space-Heaters'
ALARMS='https://www.cpsc.gov/Newsroom/News-Releases/2026/CPSC-Issues-Winter-Weather-Safety-Tips-to-Prevent-Fires-and-Carbon-Monoxide-Poisoning'
HVAC='https://www.energystar.gov/products/energy_star_home_upgrade/clean_heating_cooling'
SEPTIC='https://www.epa.gov/septic/how-care-your-septic-system'
DRYER='https://www.usfa.fema.gov/prevention/home-fires/prevent-fires/basement-and-garage/'
# Rule IDs stable, not a complete home inspection checklist. Annual fuel service is professional.
# EPA intervals depend on system type; user can explicitly override with qualified guidance.
RULES={
 'filter':('hvac','Inspect HVAC air filter',1,'months','Check monthly; replace/clean as needed according to the equipment instructions.',HVAC,False),
 'hvac-service':('hvac','HVAC professional service',1,'years','Annual pre-season professional check-up; confirm separate heating/cooling requirements.',HVAC,True),
 'gas-service':('gas fireplace','Gas fireplace professional inspection',1,'years','Have fuel-burning equipment inspected by a qualified professional; confirm cleaning scope.',CPSC,True),
 'wood-service':('wood fireplace','Wood fireplace and chimney professional inspection',1,'years','Have fuel-burning equipment, chimney and vents inspected professionally.',CPSC,True),
 'smoke-test':('smoke alarms','Test smoke alarms',1,'months','Test monthly and follow the alarm manufacturer instructions.',ALARMS,False),
 'co-test':('co alarms','Test CO alarms',1,'months','Test monthly; never ignore a sounding alarm.',ALARMS,False),
 'dryer-vent':('vented dryer','Clean dryer vent ductwork',1,'years','Clean ductwork yearly; use professional help where necessary.',DRYER,False),
 'septic-inspect':('septic','Septic professional inspection',3,'years','Typical household inspection at least every three years; alternative systems may need annual service.',SEPTIC,True),
 'septic-pump':('septic','Review septic pumping need',3,'years','Typical pumping every three to five years; confirm actual need and interval with professional.',SEPTIC,True),
 'fuel-water-heater':('gas water heater','Gas water heater professional inspection',1,'years','Annual qualified inspection of fuel-burning equipment.',CPSC,True),
}
CATEGORIES=sorted({v[0] for v in RULES.values()}|{'outdoor plumbing','gutters','roof','sump pump','irrigation','water heater','dishwasher','refrigerator','washing machine','well'})
ALIASES={'air conditioning':'hvac','heat pump':'hvac','furnace':'hvac','smoke detectors':'smoke alarms','carbon monoxide alarms':'co alarms','co detectors':'co alarms','septic system':'septic','outdoor faucets':'outdoor plumbing','heat pumps':'hvac','gas fireplaces':'gas fireplace','smoke detector':'smoke alarms','carbon monoxide detectors':'co alarms','dryer':'vented dryer','gas fireplace insert':'gas fireplace'}
DATE=r'(?:today|yesterday|tomorrow|\d{4}-\d{2}-\d{2})'
P=r'(?:main residence|primary residence|primary home|main house|our house|home|rental property|rental house|rental)'

def init(db):
    db.executescript('''
    CREATE TABLE IF NOT EXISTS assets_16(id INTEGER PRIMARY KEY AUTOINCREMENT, property TEXT NOT NULL, category TEXT NOT NULL, label TEXT COLLATE NOCASE NOT NULL, UNIQUE(property,category,label));
    CREATE TABLE IF NOT EXISTS applicability_16(property TEXT,category TEXT,answer TEXT NOT NULL,PRIMARY KEY(property,category));
    CREATE TABLE IF NOT EXISTS plans_16(asset INTEGER NOT NULL,rule TEXT NOT NULL,maintenance INTEGER NOT NULL UNIQUE,PRIMARY KEY(asset,rule));
    CREATE TABLE IF NOT EXISTS declined_16(asset INTEGER,rule TEXT,PRIMARY KEY(asset,rule));
    CREATE TABLE IF NOT EXISTS providers_16(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT COLLATE NOCASE UNIQUE NOT NULL,contact TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS cases_16(id INTEGER PRIMARY KEY AUTOINCREMENT,maintenance INTEGER NOT NULL,provider INTEGER,state TEXT NOT NULL,followup TEXT,quote_cents INTEGER,appointment TEXT,created TEXT NOT NULL);
    CREATE UNIQUE INDEX IF NOT EXISTS cases16_open ON cases_16(maintenance) WHERE state NOT IN ('closed','canceled');
    CREATE TABLE IF NOT EXISTS service_details_16(history INTEGER PRIMARY KEY,cents INTEGER,provider INTEGER,notes TEXT NOT NULL DEFAULT '',actor TEXT NOT NULL,case_id INTEGER);
    CREATE TABLE IF NOT EXISTS changes_16(id INTEGER PRIMARY KEY AUTOINCREMENT,actor TEXT NOT NULL,stamp TEXT NOT NULL,kind TEXT NOT NULL,item INTEGER,detail TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS visits_16(id INTEGER PRIMARY KEY AUTOINCREMENT,asset INTEGER NOT NULL,day TEXT NOT NULL,work TEXT COLLATE NOCASE NOT NULL,cents INTEGER,provider INTEGER,notes TEXT NOT NULL DEFAULT '',actor TEXT NOT NULL,UNIQUE(asset,day,work));
    CREATE TABLE IF NOT EXISTS case_calendar_16(case_id INTEGER PRIMARY KEY,event_id TEXT,calendar TEXT NOT NULL,start TEXT NOT NULL,end TEXT NOT NULL,title TEXT NOT NULL,state TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS proposals_16(scope TEXT PRIMARY KEY,token TEXT NOT NULL,command TEXT NOT NULL,expires REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS case_followup_162(case_id INTEGER PRIMARY KEY,reminder_id TEXT,day TEXT NOT NULL,title TEXT NOT NULL,state TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS case_focus_162(scope TEXT PRIMARY KEY,case_id INTEGER NOT NULL,expires REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS visit_group_162(visit INTEGER PRIMARY KEY,state TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS visit_plans_162(visit INTEGER NOT NULL,plan INTEGER NOT NULL,history INTEGER UNIQUE,PRIMARY KEY(visit,plan));
    CREATE TABLE IF NOT EXISTS weather_16(property TEXT PRIMARY KEY,location TEXT NOT NULL,attempt REAL NOT NULL,updated REAL,periods TEXT);
    ''')
    db.commit()

def property_id(s):
    return 'rental' if s.lower().startswith('rental') else 'home'

def category(s):
    s=s.strip().casefold(); s=ALIASES.get(s,s)
    if s not in CATEGORIES: raise ValueError('Unknown asset category. Supported: '+', '.join(CATEGORIES))
    return s

def clean(s,limit=160):
    s=s.strip()
    if not s or len(s)>limit or any(ord(c)<32 for c in s):raise ValueError('Please provide a short single-line value.')
    if re.search(r'\b(?:password|passcode|access code|social security|api key|routing number)\b',s,re.I):raise ValueError('Do not put secrets in shared property records.')
    return s

def stamp(agent):return agent.now().isoformat()

def audit(agent,db,scope,kind,ident,detail):
    db.execute('INSERT INTO changes_16(actor,stamp,kind,item,detail) VALUES(?,?,?,?,?)',(scope,stamp(agent),kind,ident,json.dumps(detail,ensure_ascii=False)))

def get_asset(db,ident):
    row=db.execute('SELECT id,property,category,label FROM assets_16 WHERE id=?',(ident,)).fetchone()
    if not row:raise ValueError('Unknown asset. Show property assets first.')
    return row

def get_plan(db,ident):
    row=db.execute('SELECT id,title,interval_n,unit,last_done,next_due,reminder_id,state FROM maintenance_10 WHERE id=? AND id IN (SELECT maintenance FROM plans_16)',(ident,)).fetchone()
    if not row:raise ValueError('Unknown property maintenance plan. Show maintenance recommendations.')
    return row

def get_case(db,ident):
    row=db.execute('SELECT id,maintenance,provider,state,followup,quote_cents,appointment FROM cases_16 WHERE id=?',(ident,)).fetchone()
    if not row:raise ValueError('Unknown service case. Show service cases.')
    return row

def get_provider(db,ident):
    row=db.execute('SELECT id,name,contact FROM providers_16 WHERE id=?',(ident,)).fetchone()
    if not row:raise ValueError('Unknown contractor. Show contractors.')
    return row

def day(agent,value,past=False):
    today=agent.now().date()
    value=value.lower()
    d=today+dt.timedelta(days={'today':0,'yesterday':-1,'tomorrow':1}[value]) if value in ('today','yesterday','tomorrow') else dt.date.fromisoformat(value)
    if past and d>today:raise ValueError('Service completion cannot be in the future.')
    if not past and d<today:raise ValueError('Choose today or a future date.')
    return d

def money(value):
    d=decimal.Decimal(value.replace(',',''))
    if not d.is_finite() or not 0<=d<=1000000 or d*100!=int(d*100):raise ValueError('Use a nonnegative USD amount, with at most two decimal places.')
    return int(d*100)

AMOUNT=r'(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d{1,7}(?:\.\d{1,2})?)'

def interval(n,u):return f'{n} {u[:-1] if n==1 else u}'

def dollars(c):return 'cost unknown' if c is None else f'${c/100:,.2f}'

def inventory(db,p=None):
    rows=db.execute('SELECT id,property,category,label FROM assets_16 ORDER BY property,category,label').fetchall()
    lines=[f'Asset #{i}: {LABELS[prop]} — {label} ({cat})' for i,prop,cat,label in rows if not p or prop==p]
    return '\n'.join(lines) or 'No assets recorded for that property yet.'

def add_asset(agent,db,scope,p,cat,label):
    cat=category(cat);label=clean(label or cat)
    with db:
        if not db.execute('SELECT 1 FROM assets_16 WHERE property=? AND category=? AND label=?',(p,cat,label)).fetchone():
            db.execute('INSERT INTO assets_16(property,category,label) VALUES(?,?,?)',(p,cat,label))
        ident=db.execute('SELECT id FROM assets_16 WHERE property=? AND category=? AND label=?',(p,cat,label)).fetchone()[0]
        db.execute("INSERT INTO applicability_16 VALUES(?,?,'present') ON CONFLICT(property,category) DO UPDATE SET answer='present'",(p,cat))
        audit(agent,db,scope,'asset',ident,{'property':p,'category':cat,'label':label})
    return f'Asset #{ident}: {LABELS[p]} — {label}.\n'+recommendations(agent,db,p,asset=ident)

def recommendations(agent,db,p=None,asset=None,compact=False):
    today=agent.now().date(); lines=[]
    rows=db.execute('SELECT id,property,category,label FROM assets_16 ORDER BY property,id').fetchall()
    for i,prop,cat,label in rows:
        if p and p!=prop or asset and asset!=i:continue
        for key,(kind,title,n,u,rationale,url,professional) in RULES.items():
            if cat!=kind:continue
            if db.execute('SELECT 1 FROM declined_16 WHERE asset=? AND rule=?',(i,key)).fetchone():continue
            plan=db.execute('SELECT m.id,m.last_done,m.next_due,m.state FROM plans_16 p JOIN maintenance_10 m ON m.id=p.maintenance WHERE p.asset=? AND p.rule=?',(i,key)).fetchone()
            prefix=f'{LABELS[prop]} / {label}: {title}'
            if plan:
                ident,last,due,state=plan
                status='needs reminder review' if state!='active' else ('overdue' if due<today.isoformat() else 'due soon' if due<=(today+dt.timedelta(days=14)).isoformat() else 'scheduled')
                if compact and status=='scheduled':continue
                lines.append(f'Plan #{ident} — {prefix}: {status}; next {due}; last {last or "unknown"}.')
            else:
                lines.append(f'Asset #{i}, {key}: {prefix} — recommended; service history unknown. Every {interval(n,u)}. '+('' if compact else rationale+' '+url))
    if not compact and not asset:
        for prop in ([p] if p else LABELS):
            seen={r[0] for r in db.execute('SELECT category FROM applicability_16 WHERE property=?',(prop,))}
            unknown=[c for c in CATEGORIES if c not in seen]
            if unknown:lines.append(f'{LABELS[prop]} — unconfirmed systems (not assumed present): '+', '.join(unknown)+'.')
    return '\n'.join(lines[:24] if compact else lines) or 'No applicable maintenance recommendations recorded yet. Add property assets to begin.'

def approve(agent,db,scope,asset,key,date,n=None,unit=None):
    a=get_asset(db,asset);rule=RULES.get(key)
    if not rule or rule[0]!=a[2]:raise ValueError('That rule does not apply to this asset.')
    _,title,default_n,default_u,_,_,_=rule
    n=default_n if n is None else n;unit=unit or default_u; due=day(agent,date)
    if dt.datetime.fromisoformat(agent.start(due.isoformat(),'09:00'))<=agent.now():raise ValueError('Choose tomorrow or a future date; the 9 AM reminder time has passed.')
    h.next_date(due,n,unit)
    existing=db.execute('SELECT maintenance FROM plans_16 WHERE asset=? AND rule=?',(asset,key)).fetchone()
    if existing:return f'Plan #{existing[0]} already exists; no duplicate created.'
    title=f'{LABELS[a[1]]}: {a[3]} — {title}'
    # Do not silently merge a pre-existing title-based schedule into a new plan.
    legacy=db.execute('SELECT id,title FROM maintenance_10 WHERE id NOT IN (SELECT maintenance FROM plans_16)').fetchall()
    if any(records12.property_from_title(t) in (a[1],'shared') and h.words(t)&h.words(a[2]) for _,t in legacy):
        return 'A potentially overlapping legacy schedule exists. Review Show maintenance before adding this plan; no changes made.'
    with db:
        ident=db.execute("INSERT INTO maintenance_10(title,interval_n,unit,next_due,state) VALUES(?,?,?,?,'writing')",(title,n,unit,due.isoformat())).lastrowid
        db.execute('INSERT INTO plans_16 VALUES(?,?,?)',(asset,key,ident));db.execute('DELETE FROM declined_16 WHERE asset=? AND rule=?',(asset,key))
        records12.put(db,'maintenance',ident,title,scope);audit(agent,db,scope,'approve',ident,{'asset':asset,'rule':key,'due':due.isoformat(),'interval':n,'unit':unit})
    ok=h.maintenance_reminder(agent,db,ident,title,due.isoformat())
    return f'Plan #{ident}: {title}, every {interval(n,unit)}. Last service unknown. '+(f'Reminder verified for {due} at 9 AM.' if ok else 'Reminder write uncertain; check Apple Reminders before retrying.')

def record_details(db,history,scope,details):
    # Called inside existing completion transaction, before next reminder is attempted.
    if not details:return
    db.execute('INSERT INTO service_details_16(history,cents,provider,notes,actor,case_id) VALUES(?,?,?,?,?,?)',(history,details.get('cents'),details.get('provider'),details.get('notes',''),scope,details.get('case_id')))
    if details.get('group') is not None:
        if db.execute('UPDATE visit_plans_162 SET history=? WHERE visit=? AND plan=? AND history IS NULL',(history,details['group'],details['plan'])).rowcount!=1:raise ValueError('Visit link changed')
    if details.get('case_id'):
        db.execute("UPDATE cases_16 SET state='closed',followup=NULL WHERE id=?",(details['case_id'],))

def complete(agent,db,scope,plan,date,cents=None,provider=None,notes='',case=None,group=None):
    row=get_plan(db,plan);d=day(agent,date,past=True)
    pending=db.execute("SELECT g.visit FROM visit_group_162 g JOIN visit_plans_162 l ON l.visit=g.visit WHERE l.plan=? AND g.state!='complete'",(plan,)).fetchone()
    if pending and pending[0]!=group:raise ValueError(f'Visit #{pending[0]} needs review before another completion.')
    if provider:get_provider(db,provider)
    if case:
        cr=get_case(db,case)
        if cr[1]!=plan or cr[3] in ('closed','canceled','scheduling','schedule uncertain'):raise ValueError('That case is not open for this plan.')
        if provider and cr[2] and provider!=cr[2]:raise ValueError('Contractor differs from the case; correct the case first.')
        provider=provider or cr[2]
    existing=db.execute('SELECT id FROM maintenance_history_10 WHERE asset=? AND completed=?',(plan,d.isoformat())).fetchall()
    if existing:return 'That completion is already recorded. '+', '.join(f'Service #{x[0]}' for x in existing)+'. Use Correct service cost to amend it.'
    if row[4] and d.isoformat()<row[4]:
        # Historical service may be added without resetting a newer recurrence.
        with db:
            ident=db.execute('INSERT INTO maintenance_history_10(asset,completed,actor) VALUES(?,?,?)',(plan,d.isoformat(),scope)).lastrowid
            record_details(db,ident,scope,{'cents':cents,'provider':provider,'notes':notes,'group':group,'plan':plan})
            audit(agent,db,scope,'historical service',ident,{'plan':plan,'date':d.isoformat()})
        return f'Service #{ident} recorded historically; next reminder unchanged. {dollars(cents)}.'
    result=h.maintenance_done(agent,db,scope,row,d,details={'cents':cents,'provider':provider,'notes':notes,'case_id':case,'group':group,'plan':plan})
    saved=db.execute('SELECT id FROM maintenance_history_10 WHERE asset=? AND completed=?',(plan,d.isoformat())).fetchone()
    followup=retire_followup(agent,db,case) if saved and case and get_case(db,case)[3]=='closed' else ''
    return result+(f' Service #{saved[0]} — {dollars(cents)}.' if saved else '')+followup

def visit(agent,db,scope,asset,date,work,cents,provider=None,notes=''):
    a=get_asset(db,asset);d=day(agent,date,past=True);work=clean(work,150)
    if provider:get_provider(db,provider)
    # A scheduled activity should be completed against its plan, rather than double-recorded.
    plans=db.execute('SELECT m.id,m.title FROM plans_16 p JOIN maintenance_10 m ON p.maintenance=m.id WHERE p.asset=?',(asset,)).fetchall()
    if plans and not work.casefold().startswith('unrelated: '):return 'This asset has a maintenance plan. Use Record service for plan #ID to update its schedule, or explicitly label work as unrelated: ... for a separate visit. No changes made.'
    if work.casefold().startswith('unrelated: '):work=clean(work[11:])
    with db:
        existing=db.execute('SELECT id FROM visits_16 WHERE asset=? AND day=? AND work=?',(asset,d.isoformat(),work)).fetchone()
        if existing:return f'Visit #{existing[0]} already recorded. Correct visit cost if needed.'
        ident=db.execute('INSERT INTO visits_16(asset,day,work,cents,provider,notes,actor) VALUES(?,?,?,?,?,?,?)',(asset,d.isoformat(),work,cents,provider,notes,scope)).lastrowid
        audit(agent,db,scope,'unplanned service',ident,{'asset':asset,'day':d.isoformat(),'work':work})
    return f'Visit #{ident}: {LABELS[a[1]]} / {a[3]} — {work} on {d}. {dollars(cents)}. No recurring reminder created.'


def history(db,p=None,year=None):
    sql='''SELECT h.id,m.title,h.completed,d.cents,c.name,d.notes,rm.property FROM maintenance_history_10 h LEFT JOIN maintenance_10 m ON h.asset=m.id LEFT JOIN service_details_16 d ON d.history=h.id LEFT JOIN providers_16 c ON c.id=d.provider LEFT JOIN record_meta_12 rm ON rm.kind='maintenance' AND rm.item=m.id ORDER BY h.completed DESC,h.id DESC'''
    sql=sql.replace(' ORDER BY h.completed',' WHERE h.id NOT IN (SELECT history FROM visit_plans_162 WHERE history IS NOT NULL) ORDER BY h.completed')
    rows=[r for r in db.execute(sql) if (not p or r[6]==p) and (not year or r[2].startswith(year+'-'))]
    visits=[('Visit #'+str(i),LABELS[prop]+': '+label+' — '+work,d,c,name,note,prop) for i,label,work,d,c,name,note,prop in db.execute('SELECT v.id,a.label,v.work,v.day,v.cents,p.name,v.notes,a.property FROM visits_16 v JOIN assets_16 a ON a.id=v.asset LEFT JOIN providers_16 p ON p.id=v.provider') if (not p or prop==p) and (not year or d.startswith(year+'-'))]
    groups={i:(state,', '.join(str(x[0]) for x in db.execute('SELECT plan FROM visit_plans_162 WHERE visit=? ORDER BY plan',(i,)))) for i,state in db.execute('SELECT visit,state FROM visit_group_162')}
    visits=[(i,t,d,c,name,(note or '')+(' [plans '+groups[int(i.split('#')[1])][1]+'; '+groups[int(i.split('#')[1])][0]+']' if int(i.split('#')[1]) in groups else ''),prop) for i,t,d,c,name,note,prop in visits]
    rows=[('Service #'+str(r[0]),*r[1:]) for r in rows]+visits
    rows.sort(key=lambda r:r[2],reverse=True)
    total=sum(r[3] for r in rows if r[3] is not None);unknown=sum(r[3] is None for r in rows)
    lines=[f'{len(rows)} recorded services; known USD costs {dollars(total)}; {unknown} unknown cost(s).']
    lines.extend(f'{i}: {d} — {t or "Unlinked legacy service"}; {dollars(c)}'+(f'; {name}' if name else '')+(f'; {note}' if note else '') for i,t,d,c,name,note,_ in rows[:30])
    if len(rows)>30:lines.append('Showing 30 most recent entries; totals cover all matching records.')
    return '\n'.join(lines)

def cases(db,compact=False,prop=None):
    rows=db.execute('SELECT c.id,m.title,p.name,c.state,c.followup,c.quote_cents,c.appointment FROM cases_16 c JOIN maintenance_10 m ON m.id=c.maintenance LEFT JOIN providers_16 p ON p.id=c.provider ORDER BY c.id DESC').fetchall()
    if prop:rows=[r for r in rows if records12.property_from_title(r[1])==prop]
    if compact:rows=[r for r in rows if r[3] not in ('closed','canceled')]
    return '\n'.join(f'Case #{i}: {t} — {s}; contractor {p or "not assigned"}'+(f'; follow up {f}' if f else '')+(f'; quote {dollars(q)}' if q is not None else '')+(f'; reported appointment {a}' if a else '') for i,t,p,s,f,q,a in rows[:20]) or 'No open service cases.'

def case_email(agent,db,scope,ident):
    raise RuntimeError('Unavailable in the public simulation')

def schedule_case(agent,db,scope,ident,date,clock,minutes):
    cr=get_case(db,ident);plan=get_plan(db,cr[1]);d=day(agent,date)
    if cr[3] in ('closed','canceled','scheduling','scheduled','schedule uncertain'):return 'Case already scheduled, closed, canceled or needs review. No calendar changes made.'
    if not 1<=minutes<=720:raise ValueError('Duration must be 1–720 minutes.')
    start=dt.datetime.fromisoformat(agent.start(d.isoformat(),clock));end=(start.astimezone(dt.timezone.utc)+dt.timedelta(minutes=minutes)).astimezone(agent.ZONE)
    if start<=agent.now():raise ValueError('Appointment time must be in the future.')
    items,fail=h.read_events(agent,start,end)
    if fail:return 'Could not check all selected calendars. No appointment created.'
    if items:return 'A calendar conflict exists in the requested interval. Choose another time. No appointment created.'
    title='Service: '+plan[1]+f' (case {ident})';cal=agent.CFG['calendar']
    with db:
        if db.execute('SELECT 1 FROM case_calendar_16 WHERE case_id=?',(ident,)).fetchone():return 'A calendar operation already exists for this case. Review Calendar; no duplicate created.'
        db.execute("INSERT INTO case_calendar_16 VALUES(?,NULL,?,?,?,?, 'writing')",(ident,cal,start.isoformat(),end.isoformat(),title))
        db.execute("UPDATE cases_16 SET state='scheduling' WHERE id=?",(ident,))
    try:
        r=agent.apple('create_event',calendar=cal,title=title,start=start.isoformat(),end=end.isoformat(),all_day=False,recurrence=None,alarm_minutes=agent.CFG.get('event_alarm_minutes',60))
        if r.get('ok') is not True or not r.get('id'):raise RuntimeError('Missing verified acknowledgement')
    except Exception:
        with db:
            db.execute("UPDATE case_calendar_16 SET state='uncertain' WHERE case_id=?",(ident,));db.execute("UPDATE cases_16 SET state='schedule uncertain' WHERE id=?",(ident,))
        return 'Calendar write uncertain. Check Calendar; no automatic retry.'
    with db:
        db.execute("UPDATE case_calendar_16 SET event_id=?,state='verified' WHERE case_id=?",(r['id'],ident))
        db.execute("UPDATE cases_16 SET state='scheduled',appointment=?,followup=NULL WHERE id=?",(start.isoformat(),ident));audit(agent,db,scope,'schedule case',ident,{'event':r['id'],'start':start.isoformat()})
    return f'Case #{ident}: calendar appointment verified for {start:%Y-%m-%d %I:%M %p} ({minutes} minutes). No contractor was contacted.'+retire_followup(agent,db,ident)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError('Unexpected weather redirect')

def nws_json(url,contact):
    raise RuntimeError('Unavailable in the public simulation')

def weather_config(agent,p):
    cfg=agent.CFG.get('property_weather',{})
    loc=cfg.get(p) if isinstance(cfg,dict) else None
    contact=cfg.get('contact') if isinstance(cfg,dict) else None
    if not isinstance(loc,list) or len(loc)!=2 or not isinstance(contact,str) or not re.fullmatch(r'[A-Za-z0-9._+@-]{3,150}',contact):return None
    if any(type(v) not in (int,float) or not math.isfinite(v) for v in loc) or not -90<=loc[0]<=90 or not -180<=loc[1]<=180:return None
    return f'{loc[0]:.2f},{loc[1]:.2f}',contact

def refresh_weather(agent,db):
    # At most one property each housekeeping tick, no inference; explicit coarse coordinates only.
    now=time.time()
    for p in LABELS:
        config=weather_config(agent,p)
        if not config:continue
        loc,contact=config
        row=db.execute('SELECT location,attempt FROM weather_16 WHERE property=?',(p,)).fetchone()
        if row and row[0]==loc and now-row[1]<10800:continue
        with db:db.execute('INSERT INTO weather_16(property,location,attempt) VALUES(?,?,?) ON CONFLICT(property) DO UPDATE SET location=excluded.location,attempt=excluded.attempt,updated=NULL,periods=NULL',(p,loc,now))
        try:
            link=nws_json('https://api.weather.gov/points/'+loc,contact)['properties']['forecast']
            if not re.fullmatch(r'https://api\.weather\.gov/gridpoints/[A-Z]{3}/\d+,\d+/forecast',link):raise ValueError('Invalid forecast link')
            raw=nws_json(link,contact)['properties']['periods'];periods=[]
            for r in raw[:14]:
                a=dt.datetime.fromisoformat(r['startTime']);b=dt.datetime.fromisoformat(r['endTime']);v=r['temperature'];u=r['temperatureUnit']
                if a.tzinfo is None or b.tzinfo is None or b<=a or type(v) not in (int,float) or not math.isfinite(v) or u not in ('F','C'):continue
                periods.append({'start':a.isoformat(),'end':b.isoformat(),'f':v if u=='F' else v*9/5+32})
            if not periods:raise ValueError('No valid forecast periods')
            with db:db.execute('UPDATE weather_16 SET updated=?,periods=? WHERE property=? AND location=?',(time.time(),json.dumps(periods),p,loc))
        except Exception:logging.warning('Property weather unavailable for %s',p)
        break

def weather_summary(agent,db,p=None):
    now=agent.now();lines=[]
    for prop in ([p] if p else LABELS):
        config=weather_config(agent,prop)
        if not config:continue
        row=db.execute('SELECT location,updated,periods FROM weather_16 WHERE property=?',(prop,)).fetchone()
        if not row or row[0]!=config[0] or not row[1] or not 0<=time.time()-row[1]<=21600:
            lines.append(LABELS[prop]+': forecast unavailable or stale.');continue
        periods=[r for r in json.loads(row[2]) if dt.datetime.fromisoformat(r['end'])>now and dt.datetime.fromisoformat(r['start'])<now+dt.timedelta(days=3)]
        if not periods:lines.append(LABELS[prop]+': no valid upcoming forecast.');continue
        if min(r['f'] for r in periods)<=32 and db.execute("SELECT 1 FROM assets_16 WHERE property=? AND category='outdoor plumbing'",(prop,)).fetchone():
            lines.append(LABELS[prop]+': freezing temperatures possible within 3 days. Review outdoor plumbing freeze protection; follow equipment guidance. NWS forecast, not an emergency alert.')
    return '\n'.join(lines)

def seasonal(agent,db,p=None):
    month=agent.now().month;lines=[]
    for prop in ([p] if p else LABELS):
        cats={r[0] for r in db.execute('SELECT category FROM assets_16 WHERE property=?',(prop,))}
        if month in (9,10,11,12) and cats&{'gas fireplace','wood fireplace','hvac'}:lines.append(LABELS[prop]+': heating season — review professional heating/fireplace inspection status.')
        if month in (3,4,5) and 'hvac' in cats:lines.append(LABELS[prop]+': cooling season — review HVAC pre-season service.')
        if month in (10,11,12,1,2) and 'outdoor plumbing' in cats:lines.append(LABELS[prop]+': cold season — review outdoor plumbing freeze protection.')
    return '\n'.join(lines)

def daily_context(agent,db):
    day=agent.now().date().isoformat()
    due=db.execute("SELECT c.id,m.title,c.followup FROM cases_16 c JOIN maintenance_10 m ON c.maintenance=m.id WHERE c.state='awaiting reply' AND c.followup<=? ORDER BY c.followup,c.id LIMIT 8",(day,)).fetchall()
    lines=[f'Visit #{i} needs review — combined service not fully verified.' for (i,) in db.execute("SELECT visit FROM visit_group_162 WHERE state!='complete' ORDER BY visit LIMIT 8")]
    lines.extend(f'Case #{i}: follow-up reminder needs review.' for (i,) in db.execute("SELECT case_id FROM case_followup_162 WHERE state IN ('writing','uncertain','closing') LIMIT 8"))
    lines.extend(f'Case #{i}: follow up with contractor — {title} (due {d}).' for i,title,d in due)
    weather=weather_summary(agent,db)
    lines.extend(x for x in weather.splitlines() if 'freezing temperatures possible' in x)
    return '\n'.join(lines)


def briefing(agent,db):
    if not db.execute('SELECT 1 FROM assets_16 LIMIT 1').fetchone():return ''
    review='\n'.join(f'Visit #{i}: combined service needs review.' for (i,) in db.execute("SELECT visit FROM visit_group_162 WHERE state!='complete' LIMIT 8"))
    follow_review='\n'.join(f'Case #{i}: follow-up reminder needs review.' for (i,) in db.execute("SELECT case_id FROM case_followup_162 WHERE state IN ('writing','uncertain','closing') LIMIT 8"))
    bits=[recommendations(agent,db,compact=True),cases(db,compact=True),review,follow_review,seasonal(agent,db),weather_summary(agent,db)]
    return 'Property maintenance:\n'+'\n'.join(x for x in bits if x)

def natural_service(agent,db,scope,t):
    """Prepare an explicitly confirmed completion from ordinary language. Date and cost are literal, model can only select among property-scoped candidates."""
    import upgrade
    prop=upgrade.prop(t)
    if prop not in LABELS:
        if re.search(r'\bat home\b',t,re.I) and prop is None:prop='home'
        else:return 'Which property was serviced: main residence or rental property? No changes made.'
    # Reports only; negation, questions, estimated/future work and ambiguous amounts fail closed.
    if re.search(r'\b(?:not|never|didn.t|haven.t|will|would|should|could|estimate|estimated|quote|quoted|maybe|if|need to|planning)\b',t,re.I) or '?' in t:return 'Please report only work actually completed, with property, date and actual cost if known. No changes made.'
    if re.search(r'\b(?:or|either|maybe|possibly|unsure|not sure|think|might|partly|partially|almost|but)\b',t,re.I):return 'Which exact maintenance work was completed? Please confirm what actually happened. No changes made.'
    dates=re.findall(r'\b'+DATE+r'\b',t,re.I)
    if len(dates)!=1:return 'What date was the service actually completed? Include today, yesterday or YYYY-MM-DD. No changes made.'
    d=day(agent,dates[0],past=True)
    if re.search(r'\b(?:ago|last week|last month|earlier|approximately|about \$|around \$)\b',t,re.I):return 'Please state the exact service date and actual cost. No changes made.'
    amounts=re.findall(r'\$'+AMOUNT,t)
    if len(amounts)>1:return 'Which amount was the final actual service cost? No changes made.'
    cost=money(amounts[0]) if amounts else None
    # Prevent partial money parses (e.g. $12.345 or $100k); require exact complete lexical token.
    if '$' in t and (t.count('$')!=1 or not amounts or re.search(r'[-−]\s*\$',t) or not re.search(r'\$'+re.escape(amounts[0])+r'(?![\w.,])',t.rstrip('.'))):return 'Please provide the actual dollar amount in standard format. No changes made.'
    rows=db.execute('SELECT m.id,m.title,a.label,a.category FROM plans_16 p JOIN maintenance_10 m ON m.id=p.maintenance JOIN assets_16 a ON a.id=p.asset WHERE a.property=? ORDER BY m.id',(prop,)).fetchall()
    candidates=[];text=t.casefold()
    for i,title,label,cat in rows:
        aliases=[k for k,v in ALIASES.items() if v==cat]
        if any(re.search(r'(?<!\w)'+re.escape(x.lower())+r'(?!\w)',text) for x in [label,cat,*aliases]):candidates.append((i,title))
    if not candidates:
        assets=[a for a in db.execute('SELECT id,category,label FROM assets_16 WHERE property=?',(prop,)) if any(re.search(r'(?<!\w)'+re.escape(x.casefold())+r'(?!\w)',text) for x in [a[1],a[2],*[k for k,v in ALIASES.items() if v==a[1]]])]
        if len(assets)==1 and not db.execute('SELECT 1 FROM plans_16 WHERE asset=?',(assets[0][0],)).fetchone() and not re.search(r'\b(?:and|also|plus|both|as well as)\b',text):
            # Store a bounded literal report rather than a model-invented description or cost.
            a=assets[0];work=clean(re.sub(r'\s+',' ',t),150)
            if ';' in work:return 'Please describe one completed visit without semicolons. No changes made.'
            command=f'Record visit for asset #{a[0]} {d.isoformat()}: {work}'+(f'; cost ${cost/100:.2f}' if cost is not None else '')
            return propose(db,scope,command,f'Proposed one-time visit — {LABELS[prop]} / {a[2]} on {d}, {dollars(cost)}. No recurring schedule will be changed.')
        return 'I could not match one service to a recorded asset and plan at that property. Show property assets or maintenance recommendations. No changes made.'
    # A named asset is stronger evidence than its general category. Multiple named assets require a separate workflow.
    named={r[0] for r in rows if r[2]!=r[3] and re.search(r'(?<!\w)'+re.escape(r[2].lower())+r'(?!\w)',text)}
    if named:candidates=[r for r in candidates if r[0] in named]
    candidate_assets={r[0] for r in db.execute('SELECT asset,maintenance FROM plans_16') if r[1] in {x[0] for x in candidates}}
    if len(candidate_assets)>1:return 'Which exact asset was serviced? More than one matching system is recorded. No changes made.'
    if re.search(r'\b(?:and|also|as well as|plus|both)\b',text):
        # Only the known same-asset HVAC service + filter combination is auto-proposed for now.
        # Other compound work must clarify, not silently discard a clause.
        if re.search(r'\b(?:serviced|service|tune-up)\b',text) and re.search(r'\bfilters?\b',text) and re.search(r'\b(?:replaced|changed|cleaned|checked|inspected)\b',text):
            ids=[r[0] for r in candidates]; linked=[r for r in db.execute('SELECT asset,rule,maintenance FROM plans_16') if r[2] in ids]
            if len(linked)==2 and len({r[0] for r in linked})==1 and {r[1] for r in linked}=={'filter','hvac-service'} and not re.search(r'\b(?:roof|gutter|fireplace|plumbing|dryer|dishwasher|repaired|installed)\b',text):
                cmd='Record combined service for plans '+','.join(str(i) for i in sorted(ids))+' '+d.isoformat()+(f' ${cost/100:.2f}' if cost is not None else '')
                return propose(db,scope,cmd,'Proposed completion of both maintenance plans — '+ '; '.join(r[1] for r in candidates)+f' on {d}, total {dollars(cost)}. One visit, two maintenance completions.')
        return 'Multiple activities mentioned. Which exact maintenance tasks were completed, and was there one total cost? No changes made.'
    if len(candidates)>12:return 'Too many matching plans. Please name the specific asset and work. No changes made.'
    if len(candidates)==1:
        chosen=candidates[0]
    else:
        # Focused model selection only; no writes, and human confirms the actual plan.
        try:
            out=h.model_json(agent,'Choose the single maintenance plan that the user says was actually completed, not merely related equipment. Use only the supplied integer ID, or null if unclear. Do not infer missing work.',{'report':t[:600],'plans':candidates[:12]},{'plan':{'type':['integer','null']}},timeout=25)
            chosen=next((r for r in candidates if r[0]==out['plan']),None)
        except Exception:chosen=None
        if not chosen:return 'Which exact maintenance plan was completed?\n'+'\n'.join(f'Plan #{i}: {title}' for i,title in candidates[:12])+'\nNo changes made.'
    rule=db.execute('SELECT rule FROM plans_16 WHERE maintenance=?',(chosen[0],)).fetchone()[0]
    evidence={
        'filter':r'\bfilters?\b', 'hvac-service':r'\b(?:serviced|inspected|tune-up|maintenance)\b',
        'gas-service':r'\b(?:serviced|inspected)\b','wood-service':r'\b(?:serviced|inspected)\b',
        'fuel-water-heater':r'\b(?:serviced|inspected)\b', 'smoke-test':r'\btested\b','co-test':r'\btested\b',
        'dryer-vent':r'\b(?:vents?|ducts?|ductwork)\b','septic-inspect':r'\binspected\b','septic-pump':r'\bpumped\b',
    }.get(rule)
    if not evidence or not re.search(evidence,text) or rule=='hvac-service' and re.search(r'\bfilters?\b',text) or rule=='dryer-vent' and not re.search(r'\bcleaned\b',text) or re.search(r'\b(?:repaired|installed)\b',text) or rule not in ('filter',) and re.search(r'\breplaced\b',text):
        return 'Which exact maintenance plan was completed? The reported work may be a separate visit. No changes made.'
    command=f'Record service for plan #{chosen[0]} {d.isoformat()}'+(f' ${cost/100:.2f}' if cost is not None else '')
    return propose(db,scope,command,f'Proposed completion — {chosen[1]} on {d}, {dollars(cost)}. This will update its recurring reminder.')

def propose(db,scope,command,description):
    token=secrets.token_hex(3)
    with db:db.execute('INSERT OR REPLACE INTO proposals_16 VALUES(?,?,?,?)',(scope,token,command,time.time()+600))
    return f'{description} No service recorded yet. Reply Confirm property {token} to save, or Cancel property {token}.'


def combined_service(agent,db,scope,ids,date,cents):
    """One paid visit, two or more independently verified completions. No blind retries.
    A durable visit/link journal survives native write failures; partial work requires review.
    """
    ids=sorted(set(ids));d=day(agent,date,past=True).isoformat()
    if not 2<=len(ids)<=6:raise ValueError('Choose two to six distinct plans.')
    rows=[get_plan(db,i) for i in ids]
    assets=[db.execute('SELECT asset FROM plans_16 WHERE maintenance=?',(i,)).fetchone()[0] for i in ids]
    if len(set(assets))!=1:raise ValueError('Combined service must belong to one asset.')
    asset=assets[0];work='Combined maintenance plans '+','.join(map(str,ids))
    old=db.execute('SELECT v.id,g.state FROM visits_16 v JOIN visit_group_162 g ON g.visit=v.id WHERE v.asset=? AND v.day=? AND v.work=?',(asset,d,work)).fetchone()
    if old:return f'Visit #{old[0]} already recorded ({old[1]}). No automatic retry; review service history.'
    for row in rows:
        if row[-1]!='active' or row[4] and d<=row[4] or db.execute('SELECT 1 FROM maintenance_history_10 WHERE asset=? AND completed=?',(row[0],d)).fetchone():raise ValueError('A plan is already completed, historical or needs review; combined visit not recorded.')
        if db.execute("SELECT 1 FROM visit_plans_162 l JOIN visit_group_162 g ON g.visit=l.visit WHERE l.plan=? AND g.state!='complete'",(row[0],)).fetchone():raise ValueError('A previous combined visit needs review.')
        if db.execute("SELECT 1 FROM cases_16 WHERE maintenance=? AND state NOT IN ('closed','canceled')",(row[0],)).fetchone():raise ValueError('A linked service case is open; record that case separately to avoid inconsistent coordination.')
        try:
            native=agent.apple('task_state',calendar=agent.CFG['reminders'],id=row[6])
            if native.get('completed') or native.get('title')!='Maintenance: '+row[1] or native.get('date')!=row[5]:raise ValueError('Reminder differs from stored plan')
        except Exception:raise ValueError('Could not verify all original reminders. Combined visit not recorded.')
    with db:
        db.execute('BEGIN IMMEDIATE')
        if any(get_plan(db,r[0])!=r for r in rows):raise ValueError('Maintenance changed during preparation; review and try again.')
        v=db.execute('INSERT INTO visits_16(asset,day,work,cents,actor) VALUES(?,?,?,?,?)',(asset,d,work,cents,scope)).lastrowid
        db.execute("INSERT INTO visit_group_162 VALUES(?,'in progress')",(v,))
        db.executemany('INSERT INTO visit_plans_162(visit,plan) VALUES(?,?)',[(v,i) for i in ids])
        audit(agent,db,scope,'combined visit',v,{'plans':ids,'day':d})
    replies=[];ok=True
    for i in ids:
        try:replies.append(complete(agent,db,scope,i,d,notes=f'Part of Visit #{v}; cost recorded once on visit',group=v))
        except Exception:ok=False;break
        link=db.execute('SELECT history FROM visit_plans_162 WHERE visit=? AND plan=?',(v,i)).fetchone()[0]
        if link is None or get_plan(db,i)[-1]!='active':ok=False;break
    with db:db.execute('UPDATE visit_group_162 SET state=? WHERE visit=?',('complete' if ok else 'needs review',v))
    return f'Visit #{v}: total {dollars(cents)}, counted once. '+('All linked maintenance schedules updated.' if ok else 'Partial or uncertain completion; check Reminders and service history. No automatic retry.')+'\n'+'\n'.join(replies)


def ensure_followup(agent,db,ident,date):
    """Create or reschedule one owned reminder, never blindly replay a failed write."""
    date=date.isoformat() if isinstance(date,dt.date) else date
    cr=get_case(db,ident); title=f'Contractor follow-up (case {ident}): '+get_plan(db,cr[1])[1]
    old=db.execute('SELECT reminder_id,day,title,state FROM case_followup_162 WHERE case_id=?',(ident,)).fetchone()
    if old and old[3] in ('writing','uncertain','closing'):return ' Follow-up reminder needs review; check Apple Reminders. No automatic retry.'
    alarm=agent.start(date,'09:00')
    if dt.datetime.fromisoformat(alarm)<=agent.now():alarm=None
    cal=agent.CFG['reminders'];existing=None
    if old and old[3]=='active':
        try:
            existing=agent.apple('task_state',calendar=cal,id=old[0])
            if existing.get('title')!=old[2] or existing.get('date')!=old[1]:raise ValueError('Reminder changed')
        except Exception:
            with db:db.execute("UPDATE case_followup_162 SET state='uncertain' WHERE case_id=?",(ident,))
            return ' Existing follow-up reminder needs review. No automatic retry.'
        if not existing.get('completed') and old[1]==date:return ' Follow-up reminder already recorded for that day.'
    with db:
        db.execute("INSERT INTO case_followup_162 VALUES(?,?,?,?,'writing') ON CONFLICT(case_id) DO UPDATE SET day=excluded.day,title=excluded.title,state='writing'",(ident,None,date,title))
    try:
        if existing and not existing.get('completed'):
            r=agent.apple('reschedule_task',calendar=cal,id=old[0],title=old[2],original_date=old[1],date=date,alarm_time=alarm)
        else:r=agent.apple('add_task',calendar=cal,title=title,date=date,alarm_time=alarm)
        if not r.get('ok') or not r.get('id'):raise ValueError('No verified reminder ID')
    except Exception:
        with db:db.execute("UPDATE case_followup_162 SET state='uncertain' WHERE case_id=?",(ident,))
        return ' Follow-up reminder write uncertain; check Apple Reminders. Case date saved.'
    with db:db.execute("UPDATE case_followup_162 SET reminder_id=?,state='active' WHERE case_id=?",(r['id'],ident))
    return f' Apple follow-up reminder verified for {date}'+(' at 9 AM.' if alarm else ' (due today, no timed alarm; 9 AM has passed).')


def retire_followup(agent,db,ident):
    old=db.execute('SELECT reminder_id,day,title,state FROM case_followup_162 WHERE case_id=?',(ident,)).fetchone()
    if not old or old[3]=='closed':return ''
    if old[3]!='active':return ' Follow-up reminder needs review in Apple Reminders.'
    with db:db.execute("UPDATE case_followup_162 SET state='closing' WHERE case_id=?",(ident,))
    try:
        cal=agent.CFG['reminders'];item=agent.apple('task_state',calendar=cal,id=old[0])
        if item.get('title')!=old[2] or item.get('date')!=old[1]:raise ValueError('Reminder changed')
        if not item.get('completed'):
            r=agent.apple('complete_task',calendar=cal,id=old[0],title=old[2],original_date=old[1])
            if not r.get('ok'):raise ValueError('Completion unverified')
    except Exception:
        with db:db.execute("UPDATE case_followup_162 SET state='uncertain' WHERE case_id=?",(ident,))
        return ' Follow-up reminder cleanup uncertain; check Apple Reminders.'
    with db:db.execute("UPDATE case_followup_162 SET state='closed' WHERE case_id=?",(ident,))
    return ' Follow-up reminder closed.'


def focus_case(db,scope,ident):
    with db:
        db.execute('DELETE FROM case_focus_162 WHERE expires<?',(time.time(),))
        db.execute('INSERT OR REPLACE INTO case_focus_162 VALUES(?,?,?)',(scope,ident,time.time()+600))


def followup_context(agent,db,scope,t):
    low=t.casefold()
    if not re.match(r'^(?:i|we) (?:have |just )?sent (?:the |that |an? )?(?:inquiry|email|message)\b',low):return None
    if not re.search(r'\bfollow[ -]?up\b',low):return None
    if re.search(r'\b(?:not|never|maybe|if|or|might)\b',low):return 'Please confirm the inquiry was sent and provide a follow-up date. No changes made.'
    dates=re.findall(r'\b'+DATE+r'\b',low)
    # "sent ... today" is not the requested follow-up date; parse only its clause.
    follow=re.split(r'\bfollow[ -]?up\b',low,maxsplit=1)[1]; dates=re.findall(r'\b'+DATE+r'\b',follow)
    if len(dates)!=1:return 'What date should the contractor follow-up be due? No changes made.'
    explicit=re.findall(r'\bcase #?(\d+)\b',low)
    if len(set(explicit))>1:return 'Which service case? No changes made.'
    focused=db.execute('SELECT case_id FROM case_focus_162 WHERE scope=? AND expires>?',(scope,time.time())).fetchone()
    ident=int(explicit[0]) if explicit else focused[0] if focused else None
    if not explicit and focused and db.execute("SELECT count(*) FROM cases_16 WHERE state IN ('needs attention','awaiting reply')").fetchone()[0]!=1:return 'Which service case did you send the inquiry for? Include its case number. No changes made.'
    if ident is None:return 'Which service case did you send the inquiry for? Show service cases first. No changes made.'
    return _route(agent,db,scope,f'Inquiry sent for case #{ident} follow up {dates[0]}',f'inquiry sent for case #{ident} follow up {dates[0]}')


def discover_many(agent,db,scope,t):
    """Validate all explicit inventory declarations before writing any. Unknown clauses never guessed."""
    m=re.fullmatch(r'(?:at|for) (?:the )?('+P+r')[,]? (?:we|i) have (.+)',t,re.I)
    if m:prop,body=m[1],m[2]
    else:
        m=re.fullmatch(r'(?:we|i) have (.+?) (?:at|in) (?:the )?('+P+r')',t,re.I)
        if not m:return None
        body,prop=m[1],m[2]
    if re.search(r'\b(?:or|maybe|might|think|not|never|if|need|want|plan|will|would|should)\b',body,re.I):return None
    items=re.split(r'\s*,\s*(?:and\s+)?|\s+and\s+',body,flags=re.I)
    if not 1<=len(items)<=10:return None
    cats=[]
    for item in items:
        item=re.sub(r'^(?:a|an|the)\s+','',item.strip(),flags=re.I)
        try:cats.append(category(item))
        except ValueError:return None if len(items)==1 else 'Some assets could not be identified. Please name each type separately. No changes made.'
    return '\n'.join(add_asset(agent,db,scope,property_id(prop),cat,None) for cat in dict.fromkeys(cats))


def confirm_proposal(agent,db,scope,token,confirm):
    with db:
        row=db.execute('SELECT command,expires FROM proposals_16 WHERE scope=? AND token=?',(scope,token)).fetchone()
        if not row:return 'No matching pending property action for this chat. No changes made.'
        db.execute('DELETE FROM proposals_16 WHERE scope=? AND token=?',(scope,token))
    if not confirm:return 'Property proposal canceled. No changes made.'
    if row[1]<time.time():return 'Property proposal expired. No changes made.'
    # Command is constructed only by natural_service; exact grammar still enforced by route.
    return _route(agent,db,scope,row[0],row[0].casefold())


# All operations use literal patterns. Unsupported requests are clarified rather than passed to a write model.
def route(agent,db,scope,msg):
    t=msg.strip().rstrip('.!?');low=t.casefold()
    # Narrow domain gate so existing calendar, maintenance, and email paths stay intact.
    discovery=re.fullmatch(r'(?:we|i) have (?:a |an )?(.+?) at (?:the )?'+P,low)
    explicit=bool(re.match(r'^(?:(?:show|list|review)(?: our| me)? (?:property assets|maintenance recommendations|service history|service cases|contractors|property weather|property upkeep|property maintenance(?: plan)?)|add (?:asset|contractor) |property assets:|(?:approve|dismiss) asset #?\d+|(?:record service for|completed|complete) (?:plan|case) #?\d+|record visit for asset #?\d+|correct visit cost #?\d+|(?:confirm|cancel) property [a-f0-9]+|correct (?:service(?: cost)?|contractor) #?\d+|open (?:service )?case for plan #?\d+|draft (?:email |service )?inquiry for case #?\d+|(?:inquiry sent for|sent inquiry for|record quote for|quote for|record appointment for|cancel) case #?\d+|(?:check|find) availability for case #?\d+|check (?:email|correspondence) for case #?\d+|schedule case #?\d+)',low))
    natural=bool(re.match(r'^(?:we|i) (?:had|got) .+ (?:serviced|inspected|cleaned|repaired|replaced|tested|pumped)\b',low) or re.match(r'^(?:the |our ).+ (?:was|were) (?:serviced|inspected|cleaned|repaired|replaced|tested|pumped)\b',low)) and bool(db.execute('SELECT 1 FROM assets_16 LIMIT 1').fetchone())
    from live_email15 import authorized
    if low in ('cancel that request','never mind','nevermind') and authorized(agent,scope) and db.execute("SELECT 1 FROM sqlite_master WHERE name='proposals_16'").fetchone() and db.execute('SELECT 1 FROM proposals_16 WHERE scope=?',(scope,)).fetchone():
        with db:db.execute('DELETE FROM proposals_16 WHERE scope=?',(scope,))
        return 'Canceled the pending property request. No changes made.'
    # These declaration/follow-up grammars intentionally exclude questions and generic reminders.
    if '?' in msg and discovery:return 'Are you asking about an existing asset, or reporting one? No changes made.'
    declaration=bool(re.match(r'^(?:(?:at|for) (?:the )?'+P+r'[,]? )?(?:we|i) have ',low)) and '?' not in msg
    follow=bool(re.match(r'^(?:i|we) (?:have |just )?sent (?:the |that |an? )?(?:inquiry|email|message)\b',low)) and bool(re.search(r'\bfollow[ -]?up\b',low))
    if follow and '?' in msg:return 'Please state which inquiry you sent and the follow-up date. No changes made.'
    if (follow or discovery) and not authorized(agent,scope):
        return 'Property management is available only in authorized household chat. No changes made.'
    if (declaration or follow) and authorized(agent,scope):
        try:
            reply=followup_context(agent,db,scope,t) if follow else discover_many(agent,db,scope,t)
            if reply is not None:return reply
        except (ValueError,decimal.InvalidOperation) as exc:return 'No changes made: '+str(exc)
    if not explicit and not natural and not (discovery and ALIASES.get(discovery[1],discovery[1]) in CATEGORIES):
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='case_focus_162'").fetchone() and db.execute('SELECT 1 FROM case_focus_162 WHERE scope=?',(scope,)).fetchone():
            with db:db.execute('DELETE FROM case_focus_162 WHERE scope=?',(scope,))
        return None
    from live_email15 import authorized
    if not authorized(agent,scope):return 'Property management is available only in authorized household chat.'
    if '?' in msg and (natural or discovery or declaration) and not explicit:return 'Please report work actually completed, not a question. No changes made.'
    try:return natural_service(agent,db,scope,t) if natural and not explicit else _route(agent,db,scope,t,low)
    except (ValueError,decimal.InvalidOperation):return 'No changes made: '+str(__import__('sys').exc_info()[1])
    except sqlite3.IntegrityError:return 'That record conflicts with an existing record. Check current property records; no duplicate created.'

def _route(agent,db,scope,t,low):
    m=re.fullmatch(r'record combined service for plans (\d+(?:,\d+){1,5}) ('+DATE+r')(?: \$'+AMOUNT+r')?',low)
    if m:return combined_service(agent,db,scope,[int(x) for x in m[1].split(',')],m[2],money(m[3]) if m[3] else None)
    m=re.fullmatch(r'(confirm|cancel) property ([a-f0-9]{6})',low)
    if m:return confirm_proposal(agent,db,scope,m[2],m[1]=='confirm')
    m=re.fullmatch(r'(?:show|list)(?: our| me)? property assets(?: (?:at|for) (?:the )?('+P+'))?',t,re.I)
    if m:return inventory(db,property_id(m[1]) if m[1] else None)
    m=re.fullmatch(r'(?:show|review|list)(?: our| me)? (?:maintenance recommendations|property upkeep|property maintenance plan|property maintenance)(?: (?:at|for) (?:the )?('+P+'))?',t,re.I)
    if m:
        p=property_id(m[1]) if m[1] else None
        return '\n'.join(x for x in (recommendations(agent,db,p),seasonal(agent,db,p),weather_summary(agent,db,p)) if x)
    m=re.fullmatch(r'(?:we|i) have (?:a |an )?(.+?) at (?:the )?('+P+')',t,re.I)
    if m:return add_asset(agent,db,scope,property_id(m[2]),m[1],None)
    m=re.fullmatch(r'add asset (?:at|for) (?:the )?('+P+r'): ([^;]+)(?:; name (.+))?',t,re.I)
    if m:return add_asset(agent,db,scope,property_id(m[1]),m[2],m[3])
    m=re.fullmatch(r'property assets: (?:the )?('+P+r') has no (.+)',t,re.I)
    if m:
        p=property_id(m[1]);cat=category(m[2])
        if db.execute('SELECT 1 FROM assets_16 WHERE property=? AND category=?',(p,cat)).fetchone():return 'An asset is already recorded. No changes made; review inventory first.'
        with db:db.execute("INSERT INTO applicability_16 VALUES(?,?,'absent') ON CONFLICT(property,category) DO UPDATE SET answer='absent'",(p,cat))
        return f'Recorded {cat} as not applicable at {LABELS[p]}.'
    m=re.fullmatch(r'approve asset #?(\d+) ([a-z-]+) (?:starting|on) ('+DATE+r')(?: every (\d+) (days|weeks|months|years))?',low)
    if m:return approve(agent,db,scope,int(m[1]),m[2],m[3],int(m[4]) if m[4] else None,m[5])
    m=re.fullmatch(r'dismiss asset #?(\d+) ([a-z-]+)',low)
    if m:
        a=get_asset(db,int(m[1]));key=m[2]
        if key not in RULES or RULES[key][0]!=a[2]:raise ValueError('Rule not applicable.')
        if db.execute('SELECT 1 FROM plans_16 WHERE asset=? AND rule=?',(a[0],key)).fetchone():return 'Already an approved plan; do not dismiss it as a recommendation.'
        with db:db.execute('INSERT OR IGNORE INTO declined_16 VALUES(?,?)',(a[0],key))
        return 'Recommendation dismissed; no reminder created.'
    m=re.fullmatch(r'(?:record service for|completed|complete) plan #?(\d+) (?:on )?('+DATE+r')(?: (?:for |cost )?\$'+AMOUNT+r')?(?: by contractor #?(\d+))?(?:; notes: (.+))?',t,re.I)
    if m:return complete(agent,db,scope,int(m[1]),m[2],money(m[3]) if m[3] else None,int(m[4]) if m[4] else None,clean(m[5],500) if m[5] else '')
    m=re.fullmatch(r'(?:record service for|completed|complete) case #?(\d+) (?:on )?('+DATE+r')(?: (?:for |cost )?\$'+AMOUNT+r')?(?:; notes: (.+))?',t,re.I)
    if m:
        cr=get_case(db,int(m[1]));return complete(agent,db,scope,cr[1],m[2],money(m[3]) if m[3] else None,notes=clean(m[4],500) if m[4] else '',case=cr[0])
    m=re.fullmatch(r'record visit for asset #?(\d+) (?:on )?('+DATE+r'): ([^;]+?)(?:; cost \$'+AMOUNT+r')?(?:; contractor #?(\d+))?(?:; notes: (.+))?',t,re.I)
    if m:return visit(agent,db,scope,int(m[1]),m[2],m[3],money(m[4]) if m[4] else None,int(m[5]) if m[5] else None,clean(m[6],500) if m[6] else '')
    m=re.fullmatch(r'correct visit cost #?(\d+) (?:to )?\$'+AMOUNT,low)
    if m:
        ident=int(m[1]);c=money(m[2]);old=db.execute('SELECT cents FROM visits_16 WHERE id=?',(ident,)).fetchone()
        if not old:raise ValueError('Unknown visit.')
        with db:
            db.execute('UPDATE visits_16 SET cents=?,actor=? WHERE id=?',(c,scope,ident));audit(agent,db,scope,'correct visit cost',ident,{'old':old[0],'new':c})
        return f'Visit #{ident} cost corrected to {dollars(c)}.'
    m=re.fullmatch(r'correct service(?: cost)? #?(\d+) (?:cost )?(?:to )?\$'+AMOUNT,low)
    if m:
        ident=int(m[1]);c=money(m[2]);link=db.execute('SELECT visit FROM visit_plans_162 WHERE history=?',(ident,)).fetchone()
        if link:return f'This service belongs to Visit #{link[0]}. Use Correct visit cost #{link[0]} to update the total once.'
        old=db.execute('SELECT cents FROM service_details_16 WHERE history=?',(ident,)).fetchone()
        if not db.execute('SELECT 1 FROM maintenance_history_10 WHERE id=?',(ident,)).fetchone():raise ValueError('Unknown service record.')
        with db:
            db.execute("INSERT INTO service_details_16(history,cents,actor) VALUES(?,?,?) ON CONFLICT(history) DO UPDATE SET cents=excluded.cents,actor=excluded.actor",(ident,c,scope));audit(agent,db,scope,'correct cost',ident,{'old':old[0] if old else None,'new':c})
        return f'Service #{ident} cost corrected to {dollars(c)}. Reminder unchanged.'
    m=re.fullmatch(r'(?:show|list)(?: our| me)? service history(?: (?:for|at) (?:the )?('+P+r'))?(?: (?:in|for) (\d{4}))?',low)
    if m:return history(db,property_id(m[1]) if m[1] else None,m[2])
    m=re.fullmatch(r'add contractor ([^;]+)(?:; contact (.+))?',t,re.I)
    if m:
        name=clean(m[1]);contact=clean(m[2]) if m[2] else ''
        with db:
            if not db.execute('SELECT 1 FROM providers_16 WHERE name=?',(name,)).fetchone():db.execute('INSERT INTO providers_16(name,contact) VALUES(?,?)',(name,contact))
            row=db.execute('SELECT id,contact FROM providers_16 WHERE name=?',(name,)).fetchone()
        return f'Contractor #{row[0]}: {name}. '+('Existing contact retained; use explicit correction.' if contact and contact!=row[1] else 'Saved.')
    m=re.fullmatch(r'correct contractor #?(\d+) contact (.+)',t,re.I)
    if m:
        ident=int(m[1]);old=get_provider(db,ident);new=clean(m[2])
        with db:db.execute('UPDATE providers_16 SET contact=? WHERE id=?',(new,ident));audit(agent,db,scope,'contact correction',ident,{'old':old[2],'new':new})
        return 'Contractor contact updated.'
    if low in ('show contractors','list contractors'):
        return '\n'.join(f'Contractor #{i}: {name} — {contact or "contact unknown"}' for i,name,contact in db.execute('SELECT id,name,contact FROM providers_16 ORDER BY name LIMIT 40')) or 'No contractors saved.'
    m=re.fullmatch(r'open (?:service )?case for plan #?(\d+)(?: with contractor #?(\d+))?',low)
    if m:
        plan=int(m[1]);get_plan(db,plan);provider=int(m[2]) if m[2] else None
        if provider:get_provider(db,provider)
        row=db.execute("SELECT id FROM cases_16 WHERE maintenance=? AND state NOT IN ('closed','canceled')",(plan,)).fetchone()
        if row:
            focus_case(db,scope,row[0]);return f'Case #{row[0]} already open for this plan.'
        with db:ident=db.execute("INSERT INTO cases_16(maintenance,provider,state,created) VALUES(?,?,'needs attention',?)",(plan,provider,stamp(agent))).lastrowid
        focus_case(db,scope,ident)
        return f'Case #{ident} opened. Ask Draft inquiry for case #{ident}.'
    if low in ('show service cases','list service cases'):
        opened=db.execute("SELECT id FROM cases_16 WHERE state NOT IN ('closed','canceled')").fetchall()
        if len(opened)==1:focus_case(db,scope,opened[0][0])
        else:
            with db:db.execute('DELETE FROM case_focus_162 WHERE scope=?',(scope,))
        return cases(db)
    m=re.fullmatch(r'draft (?:email |service )?inquiry for case #?(\d+)',low)
    if m:
        cr=get_case(db,int(m[1]));plan=get_plan(db,cr[1]);provider=get_provider(db,cr[2]) if cr[2] else None
        if cr[3] in ('closed','canceled'):return 'That case is closed or canceled.'
        focus_case(db,scope,cr[0])
        # Do not expose calendar details, property label, or other private records in outgoing text.
        task=plan[1].split(' — ',1)[-1]
        return f'Copyable inquiry (not sent)\nTo: {provider[2] if provider and provider[2] else "Choose and verify a contractor"}\nSubject: Request for {task}\n\nHello,\nI’m looking to arrange {task.lower()}. Could you let me know your availability, qualifications, what is included in the service, and estimated cost?\nThank you.'
    m=re.fullmatch(r'(?:inquiry sent for|sent inquiry for) case #?(\d+) (?:follow up|followup) ('+DATE+r')',low)
    if m:
        cr=get_case(db,int(m[1]));d=day(agent,m[2])
        if cr[3] not in ('needs attention','awaiting reply'):return 'Case is not waiting for an inquiry.'
        with db:db.execute("UPDATE cases_16 SET state='awaiting reply',followup=? WHERE id=?",(d.isoformat(),cr[0]))
        focus_case(db,scope,cr[0])
        return f'Case #{cr[0]} awaiting reply; follow up {d}. No email was sent by Chickadee.'+ensure_followup(agent,db,cr[0],d)
    m=re.fullmatch(r'(?:record quote for|quote for) case #?(\d+) \$'+AMOUNT,low)
    if m:
        cr=get_case(db,int(m[1]));c=money(m[2])
        if cr[3] in ('closed','canceled','scheduled','scheduling','schedule uncertain'):return 'Case is not accepting quote updates.'
        with db:db.execute("UPDATE cases_16 SET state='options received',quote_cents=?,followup=NULL WHERE id=?",(c,cr[0]))
        return f'Case #{cr[0]} quote recorded: {dollars(c)}. No acceptance or payment made.'+retire_followup(agent,db,cr[0])
    m=re.fullmatch(r'(?:check|find) availability for case #?(\d+) (today|tomorrow|\d{4}-\d{2}-\d{2})',low)
    if m:
        cr=get_case(db,int(m[1]));day(agent,m[2]);import upgrade
        return upgrade.search_availability(agent,'When are we available '+m[2])
    m=re.fullmatch(r'check (?:email|correspondence) for case #?(\d+)',low)
    if m:return case_email(agent,db,scope,int(m[1]))
    m=re.fullmatch(r'schedule case #?(\d+) (?:on )?('+DATE+r') at (\d{1,2}(?::\d{2})? ?(?:am|pm)) for (\d+) minutes',low)
    if m:return schedule_case(agent,db,scope,int(m[1]),m[2],m[3],int(m[4]))
    m=re.fullmatch(r'record appointment for case #?(\d+) (.+)',t,re.I)
    if m:
        cr=get_case(db,int(m[1]));a=clean(m[2]);
        if cr[3] in ('closed','canceled','scheduling','schedule uncertain'):return 'Case is closed, canceled or needs calendar review.'
        with db:db.execute("UPDATE cases_16 SET state='scheduled',appointment=?,followup=NULL WHERE id=?",(a,cr[0]))
        return 'Reported appointment recorded. This does not create a calendar event; explicitly schedule it using the existing calendar capability.'+retire_followup(agent,db,cr[0])
    m=re.fullmatch(r'cancel case #?(\d+)',low)
    if m:
        cr=get_case(db,int(m[1]));
        if cr[3] in ('closed','scheduling','schedule uncertain'):return 'Completed case or uncertain calendar operation cannot be canceled here.'
        with db:db.execute("UPDATE cases_16 SET state='canceled',followup=NULL WHERE id=?",(cr[0],))
        return 'Case canceled locally. Maintenance remains due. No contractor or calendar event was canceled.'+retire_followup(agent,db,cr[0])
    if low=='show property weather':return weather_summary(agent,db) or 'No weather context configured or no applicable weather recommendations. Forecasts require opt-in coarse coordinates.'
    return ('I can help with property maintenance, but need explicit details. Try “Show property assets”, “Show maintenance recommendations”, “Show service history”, “Show service cases”, or “Show contractors”. No changes made.')
