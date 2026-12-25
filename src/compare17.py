"""Isolated, synthetic end-to-end conversations through the Telegram queue."""
import contextlib, datetime as dt, json, logging, os, re, socket, sys, time
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).parent))
import chickadee_benchmark164 as b
from chickadee_benchmark164 import check,eq,has
LIVE='--live' in sys.argv
logging.disable(logging.CRITICAL)

def authorize(f,r):
    m=re.search(r'Confirm (?:change|property) [a-f0-9]{6}',r)
    check(m,'No preview to confirm')
    return f.turn(m[0])

def start(f):
    f.turn('Schedule lunch Friday at noon')
    eq(len(f.fake.events),1)
    eq(len(f.fake.writes),1)

def finish(f,approval,begin,end):
    eq(len(f.fake.writes),1)
    authorize(f,approval)
    eq(len(f.fake.events),1)
    eq(len(f.fake.writes),2)
    event=f.fake.events[0]
    eq(event['id'],'synthetic-1')
    eq(event['start'][:16],begin)
    eq(event['end'][:16],end)

def constraints(f):
    start(f)
    f.turn("Friday at 2 PM won’t work")
    eq(len(f.fake.writes),1)
    r=f.turn("Something in the afternoon")
    has(r,'12:30 PM')
    check('1:30 PM' not in r and '2:00 PM' not in r,'Excluded time offered')
    finish(f,f.turn('The first one, but make it 45 minutes'),'2026-12-04T12:30','2026-12-04T13:15')

def unrelated(f):
    start(f)
    f.turn('Actually, the delivery is Friday at 4 PM.')
    eq(len(f.fake.writes),1)
    check(not f.rows('select * from dialogue_163'),'unexpected proposal')
    eq(f.fake.events[0]['start'][11:16],'12:00')

def change_day(f):
    start(f)
    has(f.turn('How about Saturday morning?'),'8:00 AM','9:00 AM')
    finish(f,f.turn("Let's do the second one, but make it 30 minutes"),'2026-12-05T09:00','2026-12-05T09:30')

def interrupt(f):
    f.turn('Schedule lunch Friday')
    f.turn('Show my reminders')
    f.turn('3 PM')
    check(not f.fake.writes,'Stale request executed')
    has(f.turn('Back to that'),'lunch')
    r=f.turn('4 PM')
    check(not f.fake.writes,'Unreviewed write')
    authorize(f,r)
    eq(f.fake.events[0]['start'][:16],'2026-12-04T16:00')

def revise(f):
    start(f)
    old=f.turn('Actually, make it 2 PM for 45 minutes')
    new=f.turn('Actually 3 PM instead')
    authorize(f,old)
    finish(f,new,'2026-12-04T15:00','2026-12-04T15:45')

def filter_done(f):
    f.hvac()
    before=len(f.fake.writes)
    f.turn('I replaced the filter yesterday')
    reply=f.turn('At the rental')
    eq(len(f.fake.writes),before)
    has(reply,'2026-12-02','2027-01-02')
    authorize(f,reply)
    eq(f.rows('select completed from maintenance_history_10'),[('2026-12-02',)])
    eq(f.rows('select next_due from maintenance_10 where id=1'),[('2027-01-02',)])

def gutters(f):
    f.turn('We should probably get the gutters cleaned before spring.')
    has(f.turn('Both actually'),'Home','rental')
    f.turn('Just home for now')
    f.turn('February 15')
    reply=f.turn('Actually, February 18 at 10 AM')
    check(not f.fake.writes,'Unconfirmed reminder')
    authorize(f,reply)
    eq(len(f.fake.tasks),1)
    eq(f.fake.tasks[0]['title'],'Clean the gutters at home')
    eq(f.fake.tasks[0]['alarm_time'][:16],'2027-02-18T10:00')

def cancel(f):
    start(f)
    r=f.turn('Could you move lunch to 3 PM?')
    f.turn('Never mind')
    authorize(f,r)
    eq(len(f.fake.writes),1)

def semantic_open(f):
    start(f)
    r=f.turn('Could we squeeze it in after work?')
    has(r,'6:00 PM','7:00 PM')
    finish(f,f.turn('The second one'),'2026-12-04T19:00','2026-12-04T20:00')

def semantic_history(f):
    f.asset('rental','gutters')
    with f.db:f.db.execute("INSERT INTO visits_16(asset,day,work,actor) VALUES(1,'2026-11-15','Cleaned gutters','synthetic')")
    f.turn('We should clean the gutters')
    f.turn('At the rental')
    has(f.turn('Have we tackled that job recently?'),'2026-11-15')
    r=f.turn('January 9, 2027')
    check(not f.fake.writes,'Unexpected write')
    authorize(f,r)
    eq(len(f.fake.tasks),1)
    eq(f.fake.tasks[0]['title'],'Clean the gutters at the rental')

def semantic_option(f):
    start(f)
    f.turn('What else is open?')
    r=f.turn('Which slot is right in the middle of those choices?')
    has(r,'9:00 AM')
    eq(len(f.fake.writes),1)
    check(not f.rows('select * from dialogue_163'),'Model created a proposal')
    finish(f,f.turn('Make it 9 AM'),'2026-12-04T09:00','2026-12-04T10:00')

CORE=[unrelated,constraints,change_day,revise,interrupt,filter_done,gutters,cancel]
LANG=[semantic_open,semantic_history,semantic_option]

def main():
    root=Path(__file__).parent
    if not (root / '.demo').is_file() or (root / 'config.json').exists(): raise SystemExit('Run demo.py in the repository root')
    (root/'config.json').write_text(json.dumps(b.CONFIG))
    real_connect=socket.socket.connect
    def restricted(sock,address):
        if not LIVE or address!=('127.0.0.1',11434):raise RuntimeError('Network disabled')
        return real_connect(sock,address)
    def block(*args,**kwargs):raise RuntimeError('Not available in the simulation')
    with contextlib.ExitStack() as ctx:
        for path in ['subprocess.Popen','socket.socket.connect_ex','os.system']:
            ctx.enter_context(patch(path,new=block))
        ctx.enter_context(patch('socket.socket.connect',new=restricted))
        ctx.enter_context(patch('urllib.request.urlopen',new=b.local_open if LIVE else block))
        import agent,channels,inference13
        real_chat=inference13.chat
        original=dt.datetime
        anchor=original(2026,12,3,8,tzinfo=agent.ZONE)
        class Frozen(original):
            @classmethod
            def now(cls,tz=None):return anchor.astimezone(tz) if tz else anchor.replace(tzinfo=None)
        ctx.enter_context(patch.object(dt,'datetime',Frozen))
        ctx.enter_context(patch('time.time',return_value=anchor.timestamp()))
        class Chat(b.Fixture):
            def turn(self,text):
                n=len(self.turns)+1
                channels.accept_update(agent,self.db,dict(update_id=n,message={
                     'from':{'id':2},'chat':{'type':'private','id':2},'date':int(anchor.timestamp()),'text':text}))
                with patch.object(channels,'send') as send:
                    check(channels.process_one(agent,self.db) and send.call_count==1,'Queue failed')
                answer=send.call_args.args[-1]
                self.turns.append(dict(you=text,reply=answer))
                return answer
        if '--try' in sys.argv:
            print('Conversation sandbox. Thursday Dec 3, 2026 at 8 AM Eastern. Simulated household. Use fictional data.')
            print('Try “Schedule lunch Friday at noon” or “We should get the gutters cleaned before spring”. Use fictional details. Type /exit to leave.')
            with Chat(agent) as f:
                while True:
                    try:
                        msg=input('You > ').strip()
                    except (KeyboardInterrupt,EOFError):
                        break
                    if msg=='/exit':
                        break
                    if msg:
                        print('Chickadee >',f.turn(msg))
            return
        results=[]
        for fn in CORE+LANG:
            calls=[]
            def traced(payload,timeout):
                check(payload['model']=='granite4:3b','Unexpected model')
                now=time.monotonic()
                call={}
                calls.append(call)
                try:
                    if LIVE:
                        out=real_chat(payload,min(timeout,30))
                    elif fn in LANG and 'view' in payload['format']['properties']:
                        out={'view':{semantic_open:'evening',semantic_history:'history',semantic_option:'middle_option'}[fn]}
                    else:
                        raise TimeoutError('Blocked')
                    call['decision']=out.get('view',out.get('action','other'))
                    return out
                except Exception as e:
                    call['error']=type(e).__name__
                    raise
                finally:call['seconds']=round(time.monotonic()-now,3)
            result={'name':fn.__name__,'calls':calls,'passed':False}
            with Chat(agent) as f,patch.object(inference13,'chat',new=traced):
                result['turns']=f.turns
                try:
                    fn(f)
                    if fn in LANG:check(any('decision' in x for x in calls),'No valid model response')
                    result['passed']=True
                except Exception as e:
                    result['failure']=str(e)[:190]
                result['writes']=[op for op,_ in f.fake.writes]
            results.append(result)
            if LIVE:print(('PASS ' if result['passed'] else 'MISS ')+fn.__name__,flush=True)
        (root/'results.json').write_text(json.dumps(results))
if __name__=='__main__':main()
