import re, argparse, contextlib, datetime as dt, fcntl, hashlib, json, os, pathlib, shutil, socket, statistics, subprocess, sys, tempfile, time, urllib.request
from unittest.mock import patch

MODEL='granite4:3b'
MODULES='agent channels household upgrade execution12 interpretation reliability records12 conversation12 intent13 inference13 live_email15 property16 dialogue163 intent164 conversation17'.split()
CONFIG={'model':MODEL,'timezone':'America/New_York','calendar':'Demo','read_calendars':['Home'],'reminders':'Demo Tasks','chat_id':2,'allowed_senders':['test'],'telegram':{'enabled':True,'allowed_chats':{'2':['2'],'4':['4']}},'gmail':{'enabled':False,'mode':'live_search'},'property_weather':{}}
SCOPE='telegram:2:2'; OTHER='telegram:4:4'; DAY='2026-12-03'; TOMORROW='2026-12-04'

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): raise RuntimeError('Redirect blocked')
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
def local_open(req,*args,**kwargs):
    url=req.full_url if isinstance(req,urllib.request.Request) else req
    if url != 'http://127.0.0.1:11434/api/chat': raise RuntimeError('External network blocked')
    return HTTP.open(req,*args,**kwargs)
def eq(actual,expected):
    if actual!=expected: raise AssertionError(f'Expected {expected!r}; got {actual!r}')
def has(reply,*parts):
    for part in parts:
        if part.casefold() not in reply.casefold():raise AssertionError(f'Missing {part!r} in reply: {reply}')
def check(condition,reason):
    if not condition:raise AssertionError(reason)

class FakeApple:
    def __init__(self):self.events=[];self.tasks=[];self.writes=[];self.corrupt=False
    def __call__(self,op,**p):
        if op=='events':return {'items':[dict(x) for x in self.events if x['calendar']==p['calendar'] and dt.datetime.fromisoformat(x['start'])<dt.datetime.fromisoformat(p['end']) and dt.datetime.fromisoformat(x['end'])>dt.datetime.fromisoformat(p['start'])]}
        if op=='tasks':return {'items':[dict(x) for x in self.tasks if not x['completed']]}
        if op=='task_state':return dict(next(x for x in self.tasks if x['id']==p['id']))
        self.writes.append((op,p.copy()));ident='synthetic-'+str(len(self.writes))
        if op=='create_event':
            x=dict(p,id=ident,restricted=False)
            if self.corrupt:x['end']=x['start']
            self.events.append(x);return {'ok':True,'id':ident}
        if op=='update_event':
            x=next(x for x in self.events if x['id']==p['id']);x.update(start=p['start'],end=p['end']);return {'ok':True}
        if op in ('delete_event','undo_created_event'):
            self.events=[x for x in self.events if x['id']!=p['id']];return {'ok':True}
        if op=='add_task':
            self.tasks.append(dict(p,id=ident,completed=False,alarm_count=int(bool(p.get('alarm_time')))));return {'ok':True,'id':ident}
        if op=='complete_task':
            next(x for x in self.tasks if x['id']==p['id'])['completed']=True;return {'ok':True}
        if op=='reschedule_task':
            x=next(x for x in self.tasks if x['id']==p['id']);x.update(date=p['date'],alarm_time=p['alarm_time'],alarm_count=int(bool(p['alarm_time'])));return {'ok':True}
        raise AssertionError('Unsupported simulated native operation: '+op)

TABLES='assets_16 applicability_16 plans_16 maintenance_10 maintenance_history_10 service_details_16 visits_16 providers_16 cases_16 case_calendar_16 facts_10 visit_group_162 visit_plans_162 case_followup_162'.split()
class Fixture:
    def __init__(self,agent):self.a=agent;self.fake=FakeApple();self.turns=[]
    def __enter__(self):
        self.stack=contextlib.ExitStack();self.root=pathlib.Path(self.stack.enter_context(tempfile.TemporaryDirectory(dir=self.a.ROOT,prefix='case-')))
        self.stack.enter_context(patch.object(self.a,'ROOT',self.root));self.stack.enter_context(patch.object(self.a,'now',return_value=dt.datetime(2026,12,3,8,0,tzinfo=self.a.ZONE)));self.stack.enter_context(patch.object(self.a,'_apple_raw',self.fake));self.db=self.a.connect();self.stack.callback(lambda:self.db.close());return self
    def __exit__(self,*exc):return self.stack.__exit__(*exc)
    def chat(self,text,scope=SCOPE):
        t=time.monotonic();r=self.a.handle(self.db,scope,text);self.turns.append({'request':text,'scope':scope,'reply':r,'seconds':round(time.monotonic()-t,3)});return r
    def rows(self,sql,*args):return self.db.execute(sql,args).fetchall()
    def snapshot(self):return json.dumps({'tables':{t:self.rows('SELECT * FROM '+t+' ORDER BY rowid') for t in TABLES},'events':self.fake.events,'tasks':self.fake.tasks,'writes':self.fake.writes},sort_keys=True)
    def read(self,t,*parts,scope=SCOPE):
        before=self.snapshot();r=self.chat(t,scope);eq(self.snapshot(),before);has(r,*parts);return r
    def asset(self,prop='rental',category='gas fireplace',label=None):
        r=self.chat(f'Add asset at {prop}: {category}'+(f'; name {label}' if label else ''));has(r,'Asset #');return int(r.split('Asset #')[1].split(':')[0])
    def plan(self,asset,rule,when='tomorrow'):
        r=self.chat(f'Approve asset #{asset} {rule} starting {when}');has(r,'Reminder verified');return int(r.split('Plan #')[1].split(':')[0])
    def fireplace(self,prop='rental'):
        return self.plan(self.asset(prop),'gas-service')
    def hvac(self,prop='rental'):
        a=self.asset(prop,'HVAC');return self.plan(a,'filter'),self.plan(a,'hvac-service')
    def case(self,plan):
        has(self.chat('Add contractor Sample Hearth; contact service@example.invalid'),'Contractor #1');has(self.chat(f'Open service case for plan #{plan} with contractor #1'),'Case #1');return 1
    def proposal(self,request,plan,date,cost):
        before=self.snapshot();r=self.chat(request);eq(self.snapshot(),before);has(r,'Proposed completion','No service recorded yet');rows=self.rows('SELECT token,command FROM proposals_16 WHERE scope=?',SCOPE);eq(len(rows),1);token,command=rows[0];eq(command,f'Record service for plan #{plan} {date}'+(f' ${cost/100:.2f}' if cost is not None else ''));return token
    def history(self,plan,date,cents):
        eq(self.rows('SELECT h.asset,h.completed,d.cents FROM maintenance_history_10 h LEFT JOIN service_details_16 d ON h.id=d.history ORDER BY h.id'),[(plan,date,cents)])
    def record_state(self):return {t:self.rows('SELECT * FROM '+t+' ORDER BY rowid') for t in TABLES}
