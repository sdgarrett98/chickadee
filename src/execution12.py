"""Common Apple write boundary, read-back and durable journal. No automatic uncertain retries."""
import datetime as dt, json, sqlite3, threading, uuid, re
from contextlib import closing
from dateutil.parser import isoparse
LOCK=threading.RLock()
EVENT={'create_event','update_event','delete_event','undo_created_event'}
TASK={'add_task','complete_task','rename_task','reschedule_task','delete_task','reopen_task'}
READ={'probe','events','tasks','task_state'}

def init(db):
    db.execute('CREATE TABLE IF NOT EXISTS operations_12(id TEXT PRIMARY KEY, created TEXT, op TEXT, state TEXT, plan TEXT, result TEXT)')

def same(a,b): return isoparse(a)==isoparse(b)

def validate(agent,p):
    op=p['op'];cal=p.get('calendar'); title=p.get('title')
    if op not in EVENT|TASK: raise ValueError('Unsupported operation')
    if not isinstance(title,str) or not title.strip() or len(title)>300: raise ValueError('Invalid title')
    if op in EVENT and cal not in {agent.CFG['calendar'],*agent.CFG.get('read_calendars',[])}: raise ValueError('Calendar not authorized')
    if op in TASK and cal!=agent.CFG['reminders']: raise ValueError('Reminder list not authorized')
    if op not in ('create_event','add_task') and not p.get('id'): raise ValueError('Missing target identifier')
    if op in ('create_event','update_event'):
        s,e=isoparse(p['start']),isoparse(p['end'])
        if s.tzinfo is None or e.tzinfo is None or not dt.timedelta(0)<e-s<=dt.timedelta(hours=25): raise ValueError('Invalid event interval')
    if op in ('add_task','reschedule_task') and p.get('alarm_time'):
        a=isoparse(p['alarm_time']);
        if a.tzinfo is None or a.astimezone(agent.ZONE).date().isoformat()!=p.get('date'): raise ValueError('Alarm and due date disagree')

def read_event(raw,p,ident,original=False):
    a,b=(p['original_start'],p['original_end']) if original else (p['start'],p['end'])
    result=raw('events',calendar=p['calendar'],start=a,end=b)['items']
    return [x for x in result if x.get('id')==ident]

def verify(raw,p,r):
    op=p['op']; ident=r.get('id') or p.get('id')
    if not ident: raise RuntimeError('Saved record did not return an identifier')
    if op in EVENT:
        deleting=op in ('delete_event','undo_created_event')
        hits=read_event(raw,p,ident,original=deleting)
        if deleting:
            if hits: raise RuntimeError('Deleted event still present')
        elif not any(x.get('title')==p['title'] and same(x['start'],p['start']) and same(x['end'],p['end']) and ('all_day' not in p or x.get('all_day')==p['all_day']) for x in hits):
            raise RuntimeError('Saved event did not match requested values')
    elif op=='delete_task':
        # Existing bridge cannot distinguish a missing task from a failed state lookup.
        if any(x.get('id')==ident for x in raw('tasks',calendar=p['calendar'])['items']): raise RuntimeError('Deleted reminder still open')
    else:
        x=raw('task_state',calendar=p['calendar'],id=ident)
        if x.get('title')!=p.get('new_title',p['title']): raise RuntimeError('Saved reminder title mismatch')
        if op in ('add_task','reschedule_task'):
            if x.get('date')!=p.get('date') or (p.get('alarm_time') and not x.get('alarm_count')): raise RuntimeError('Saved reminder due date or alarm mismatch')
        if op in ('complete_task','reopen_task') and x.get('completed')!=(op=='complete_task'): raise RuntimeError('Reminder completion mismatch')
    return {**r,'id':ident}

def execute(agent,raw,op,**kw):
    if op in READ:
        if op=='events' and kw.get('calendar') not in {agent.CFG['calendar'],*agent.CFG.get('read_calendars',[]),*agent.CFG.get('conflict_calendars',[])}: raise ValueError('Calendar not authorized')
        if op in ('tasks','task_state') and kw.get('calendar')!=agent.CFG['reminders']: raise ValueError('Reminder list not authorized')
        return raw(op,**kw)
    p=dict(op=op,**kw); validate(agent,p)
    with LOCK,closing(sqlite3.connect(agent.ROOT/'state.db',timeout=10)) as db:
        init(db)
        # Check exact duplicates, do not silently adopt an unrelated record.
        if op=='create_event':
            items=raw('events',calendar=p['calendar'],start=p['start'],end=p['end'])['items']
            if any(x['title'].casefold()==p['title'].casefold() and same(x['start'],p['start']) and same(x['end'],p['end']) for x in items): raise ValueError('An identical event already exists; no duplicate created')
        elif op=='add_task':
            items=raw('tasks',calendar=p['calendar'])['items']
            if any(x['title'].casefold()==p['title'].casefold() and x.get('date')==p.get('date') for x in items): raise ValueError('A matching open reminder already exists; no duplicate created')
        ident=str(uuid.uuid4());db.execute('INSERT INTO operations_12 VALUES(?,?,?,?,?,NULL)',(ident,dt.datetime.now(dt.timezone.utc).isoformat(),op,'executing',json.dumps(p)));db.commit()
        try:
            r=raw(op,**kw)
            if r.get('ok') is not True: raise RuntimeError('Apple did not acknowledge write')
            r=verify(raw,p,r)
        except Exception:
            db.execute("UPDATE operations_12 SET state='uncertain',result='Check native application; do not replay automatically' WHERE id=?",(ident,));db.commit();raise
        db.execute("UPDATE operations_12 SET state='verified',result=? WHERE id=?",(json.dumps(r),ident));db.commit();return r
