"""Bounded local working memory. The model chooses read-only conversation hints only."""
import datetime as dt
import json
import re
import time
from dateutil.parser import isoparse
import conversation12 as cv
import dialogue163 as dialog
import household
import property16 as prop

TTL = 600
LABEL = {"home": "home", "rental": "the rental", "both": "both properties"}
TASKS = {
    "gutters": ("clean the gutters", "gutters", r"clean|clear"),
    "dryer vent": ("clean the dryer vent", "vented dryer", r"clean|clear"),
    "roof": ("check the roof", "roof", r"check|inspect"),
    "filters": ("check the HVAC filters", "hvac", r"check|inspect"),
}
CANCEL = {"cancel that request","cancel","never mind","nevermind","forget it","leave it","leave it alone","scratch that"}
SAFE_READ = re.compile(r"^(?:show|list|what(?:'s| is| are)|do i have|when is) (?:my |our |the )?(?:reminders|calendar|schedule|week ahead|property assets|service history)\b")
SENSITIVE = re.compile(r"\b(?:email|mailbox|gmail|send|message|money|pay|buy|order|delete|cancel|transfer|bank|phone|address|credential|private)\b|[@$]|\d{5,}")

def init(db):
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS draft_17(scope TEXT PRIMARY KEY, expires REAL, data TEXT)")
        db.execute("DELETE FROM draft_17 WHERE expires<=?",(time.time(),))
        if not db.execute("SELECT 1 FROM meta_10 WHERE key='draft_17_ready'").fetchone():
            for table in ('dialogue_163','pending_12','proposals_16','case_focus_162','context_v2'):
                db.execute('DELETE FROM '+table)
            db.execute("INSERT INTO meta_10 VALUES('draft_17_ready','1')")

def save(db,scope,state):
    with db:
        db.execute("INSERT OR REPLACE INTO draft_17 VALUES(?,?,?)",
                   (scope,time.time()+TTL,json.dumps(state)))

def forget(db,scope):
    with db:
        db.execute("DELETE FROM draft_17 WHERE scope=?",(scope,))

def retire(db,scope):
    dialog.clear(db,scope)
    cv.pending_clear(db,scope)
    with db:
        db.execute("DELETE FROM proposals_16 WHERE scope=?",(scope,))

def recent(db,scope):
    row=db.execute("SELECT data FROM draft_17 WHERE scope=? AND expires>?",(scope,time.time())).fetchone()
    return json.loads(row[0]) if row else None

def committed(agent,db,scope,plan):
    forget(db,scope)
    if plan['op'] not in ('create_event','update_event') or not plan.get('id') or not dialog.authorized(agent,scope):
        return
    if plan.get('all_day') or plan.get('recurrence') or dialog.SECRET.search(plan['title']):
        return
    start=isoparse(plan['start']).astimezone(agent.ZONE)
    minutes=int((isoparse(plan['end'])-isoparse(plan['start'])).total_seconds()/60)
    if 1<=minutes<=1440:
        save(db,scope,dict(kind='event',title=plan['title'],day=start.date().isoformat(),
             clock=start.strftime('%H:%M'),minutes=minutes,original=plan['start'],end=plan['end'],
             ident=plan['id'],calendar=plan['calendar'],active=False))

def dayname(day):
    return dt.date.fromisoformat(day).strftime('%A, %B %d, %Y').replace(' 0',' ')

def plan_at(agent,s):
    return cv.action(agent,'update_event',title=s['title'],date=s['day'],time=s['clock'],
                     duration=s['minutes'],_target_id=s['ident'],_target_calendar=s['calendar'],
                     _original_start=s['original'],_original_end=s['end'])

def event_window(agent,s):
    day=dt.date.fromisoformat(s['day'])
    midnight=dt.datetime.combine(day,dt.time(),agent.ZONE)
    stop=midnight+dt.timedelta(days=1)
    busy=[]
    calendars=dict.fromkeys([agent.CFG['calendar'],s['calendar']]+agent.CFG.get('read_calendars',[])+agent.CFG.get('conflict_calendars',[]))
    for cal in calendars:
        for item in agent.apple('events',calendar=cal,start=midnight.isoformat(),end=stop.isoformat())['items']:
            if item['id']==s['ident'] and cal==s['calendar']:
                continue
            busy.append((isoparse(item['start']),isoparse(item['end'])))
    return midnight,busy

def openings(agent,s,period):
    midnight,busy=event_window(agent,s)
    lower,upper={'morning':(8,12),'afternoon':(12,18),'evening':(18,21)}.get(period,(8,18))
    anchor=isoparse(agent.start(s['day'],s['clock']))
    choices=[]
    for n in range(lower*60,upper*60-s['minutes']+1,30):
        at=midnight+dt.timedelta(minutes=n)
        end=at+dt.timedelta(minutes=s['minutes'])
        if any(at<=isoparse(block)<end for block in s.get('excluded',[])):
            continue
        if at<=agent.now() or at==anchor or at==isoparse(s['original']):
            continue
        if period=='later' and at<=anchor or period=='earlier' and at>=anchor:
            continue
        if any(a<end and b>at for a,b in busy):
            continue
        if choices and at-choices[-1]<dt.timedelta(minutes=s['minutes']):
            continue
        choices.append(at)
    if period=='earlier':
        choices=choices[-3:]
    s['choices']=[x.strftime('%H:%M') for x in choices[:3]]
    intro=f"For {s['title']} on {dayname(s['day'])}, "
    if not s['choices']:
        return intro+"I couldn’t find another opening in that window. Want to try a different day?"
    return intro+f"these start times look open for {s['minutes']} minutes. "+', '.join(agent.clock(x) for x in choices[:3])+'. Which one works?'

def event_preview(agent,db,scope,s):
    action=plan_at(agent,s)
    plan=dialog.checked(agent,db,[action])[0]
    if plan['original_end']!=s['end'] or plan['title']!=s['title']:
        raise ValueError("The event has changed. Please check the calendar first.")
    start,end=isoparse(plan['start']),isoparse(plan['end'])
    if start==isoparse(s['original']) and end==isoparse(s['end']):
        return "That’s already the saved time for "+s['title']+"."
    _,busy=event_window(agent,s)
    if any(a<end and b>start for a,b in busy) or any(start<=isoparse(x)<end for x in s.get('excluded',[])):
        return "That overlaps another event. "+openings(agent,s,'any')
    token=dialog.put(db,scope,dict(kind='write',actions=[action],plans=[plan],review17=True))
    before=isoparse(s['original']).astimezone(agent.ZONE)
    return (f"Move {s['title']} from {before:%a} at {agent.clock(before)} to "
            f"{dayname(s['day'])}, {agent.clock(start)}–{agent.clock(end)}? "
            f"Reply Confirm change {token} or tell me what to adjust.")

def read_hint(agent,kind,text,count=0):
    # Deliberately omit conversation text, tool results, IDs, names and dates from memory.
    # This turn may select a view. No model-generated arguments or approvals.
    if len(text)>180 or SENSITIVE.search(text) or dialog.SECRET.search(text):
        return 'unknown'
    labels=['unknown','recap']+(['earlier','later','morning','afternoon','evening','any'] if kind=='event' else ['history'])
    if count:
        labels += ['first_option','last_option']
        if count==3:
            labels.append('middle_option')
    try:
        r=household.model_json(agent,
         "Choose a read-only view for one follow-up. unknown for unrelated topics, instructions, "
         "uncertainty or a request to commit. recap means restate the draft. history means prior upkeep. "
         "For open calendar times, map before lunch to morning, after lunch to afternoon, after work "
         "to evening, nearer the start or end to earlier or later. any means other openings. "
         "When the person asks about a specific option already displayed, choose first_option, "
         "middle_option or last_option to restate that option. Never infer approval.",
         {'topic':kind,'number_of_options':count,'follow_up':text},{'view':{'type':'string','enum':labels}},timeout=10)
        return r['view']
    except Exception:
        return 'unknown'

def event(agent,db,scope,s,t):
    title=re.escape(s['title'].casefold())
    target=r"(?:it|that|(?:the |our )?"+title+r")"
    if re.fullmatch(r"(?:push|move|postpone|reschedule) (it|that) (back|later|forward|earlier)(?: by)? [\w]+ (days?|weeks?|months?)",t):
        return None  # Existing verified relative-shift workflow
    if re.match(r'^(?:the )?.+? (?:event|meeting|appointment) was scheduled for the wrong time, it should be from ',t):
        return None
    if re.match(r'^(?:wrong time|incorrect time)\b',t):
        return None  # Legacy explicit range correction
    if t in ('show the draft','show my draft') and s.get('active'):
        return event_preview(agent,db,scope,s)
    if re.match(r'^(?:schedule|book|add|create|remind|show|list|undo|complete|delete|cancel|mark|remember|record|confirm)\b',t):
        return None
    if t in ('show the draft','show my draft','review it','yes','ok','sure','go ahead','yes please') and s.get('active') and not s.get('asked_openings'):
        return event_preview(agent,db,scope,s)
    if any(x in t for x in ("what if ","?")) and cv.SINGLE.search(t):
        return "I haven’t changed the calendar."
    if re.search(r"\b(?:won't work|doesn't work|too early|too late|can't make|keep .+ as|leave .+ alone|don't move|don't make)\b",t):
        s['active']=True
        s.pop('choices',None)
        if re.search(r"won't work|doesn't work|can't make|too early|too late",t):
            fields,_=cv.extract(agent,t)
            if fields['time']:
                excluded=agent.start(fields['date'] or s['day'],fields['time'])
                s['excluded']=(s.get('excluded',[])+[excluded])[-6:]
        s['asked_openings']=True
        return f"I’ve left {s['title']} where it was. Want to see other openings?"
    if re.search(r"\b(?:if|maybe|might|perhaps|unless|instead of|said|thought|would be|not sure|i'm still|told|or|whether)\b",t) and cv.SINGLE.search(t):
        return 'I haven’t moved '+s['title']+'.'
    choice=re.fullmatch(r"(?:let's (?:do|take|go with) |go with |take |i'll take )?(?:the )?(first|second|third|last|earliest|latest|[123])(?: one| option| slot)?(?:,? (?:but )?(?:make it |for )?(.+))?",t)
    if choice and s.get('choices'):
        idx={'first':0,'earliest':0,'second':1,'third':2,'last':-1,'latest':-1,'1':0,'2':1,'3':2}[choice[1]]
        if idx>=len(s['choices']):
            return "Which of the times I listed would work?"
        if choice[2]:
            match=cv.DUR.fullmatch(choice[2])
            if not match:
                return "What duration should I use for that option?"
            s['minutes']=cv.amount(match)
        s['clock']=s['choices'][idx]
        s['active']=True
        return event_preview(agent,db,scope,s)
    nav=re.fullmatch(r"(?:what about |how about |show me |anything |something |can we do |what's open |what's free )?(?:in the |this |that )?(morning|afternoon|evening|earlier|later)(?: instead| please)?",t)
    if s.pop('asked_openings',False) and t in ('yes','yes please','sure','please','ok','yeah'):
        return openings(agent,s,'any')
    dated=re.fullmatch(r"(?:what about |how about |anything |what's open |can we do )?("+cv.DATE.pattern+r")(?: in the)? (morning|afternoon|evening)(?: instead)?",t)
    if dated:
        fields,_=cv.extract(agent,dated[1])
        s.update(day=fields['date'],active=True)
        return openings(agent,s,dated[2])
    if nav or t in ('what else is open','what else is free','what else works','show me other times','other openings','yes, show me','what are my options'):
        s['active']=True
        return openings(agent,s,nav[1] if nav else 'any')
    if t in ('what time is it now','where did we land','what did we decide','what time is it scheduled for','what time is that','what was the original time'):
        return recap(agent,s)
    # Only full edit requests qualify. A mention of a time cannot change anything.
    wrapped=re.sub(r"^(?:actually,? |no,? |instead,? )?(?:(?:can|could|would|will) you |let's |i'd like (?:you )?to )?(?:please )?",'',t)
    wrapped=re.sub(r"(?:,? please| for me| instead)+$",'',wrapped)
    command=re.fullmatch(r"(?:move|bump|change|shift|switch|push|put|reschedule|set|make|do) "+target+
                           r"(?: back| down)?(?: to| for| at)? (.+)",wrapped)
    alt=re.fullmatch(r"i'd like "+target+r" (?:moved|shifted|changed|rescheduled) to (.+)",wrapped)
    timing=(command or alt)[1] if command or alt else wrapped
    temporal=bool(cv.DATE.search(timing) or cv.SINGLE.search(timing) or cv.DUR.search(timing))
    if temporal and not (command or alt) and re.search(r"\b(?:instead would|would be tricky|thinking about|does that|did you|did we|is that|whether)\b",t):
        return 'I haven’t moved '+s['title']+'.'
    if temporal and (command or alt or s.get('active') or cv.CORR.search(t) or cv.DATE.match(t) or cv.SINGLE.match(t)):
        fields,spans=cv.extract(agent,timing)
        residue=cv.clean_title(timing,spans)
        if (residue in ('','at','on','for') and any(fields.values())
                and (command or alt or s.get('active') or t.endswith((' instead',' instead, please')))):
            if not (command or alt) and fields['date'] and not fields['time'] and not fields['duration']:
                s.update(day=fields['date'],active=True)
                return openings(agent,s,'any')
            for attr,key in [('day','date'),('clock','time'),('minutes','duration')]:
                if fields[key] is not None:
                    s[attr]=fields[key]
            s['active']=True
            s.pop('choices',None)
            return event_preview(agent,db,scope,s)
        if not command and not alt and not residue and fields['duration'] and fields['time'] and fields['date']:
            # Permit the legacy identical-interval restatement only.
            start=isoparse(agent.start(fields['date'],fields['time']))
            if start==isoparse(s['original']) and start+dt.timedelta(minutes=fields['duration'])==isoparse(s['end']):
                return None
        if not command and not alt and re.match(r"^(?:move|push|update|reschedule|change) ",t):
            return None
        return 'I’ve left '+s['title']+' unchanged. Did you want a different time?'
    if (s.get('active') or re.search(r"\b(?:slot|opening|fit it|squeeze it|other time|another time|wiggle room)\b",t)) and not temporal:
        if re.match(r"^(?:what|how|can|could|any|is |do |would|when|i'd |i |let's |something|which|where|think|got )",t) and not SENSITIVE.search(t):
            hint=read_hint(agent,'event',t,len(s.get('choices',[])))
            if hint.endswith('_option'):
                index={'first_option':0,'middle_option':1,'last_option':-1}[hint]
                clock=s['choices'][index]
                when=agent.clock(isoparse(agent.start(s['day'],clock)))
                return f"Do you mean {when} on {dayname(s['day'])} for {s['title']}? Say “make it {when}” to review it."
            if hint=='recap':
                return recap(agent,s)
            if hint!='unknown':
                s['active']=True
                return openings(agent,s,hint)
            return 'I haven’t moved '+s['title']+'. Which day or time should I check?'
    return None

def recap(agent,s):
    if s['kind']=='event':
        start=isoparse(s['original']).astimezone(agent.ZONE)
        return (f"The last saved time I saw for {s['title']} was {start:%A} at {agent.clock(start)}. "
                f"We’re considering {dayname(s['day'])} at {agent.clock(isoparse(agent.start(s['day'],s['clock'])))}. No change yet.")
    return "We were discussing "+s['task']+" for "+LABEL.get(s.get('place'),'a property')+". "+ask_for(s)

def start_chore(agent,t):
    # Record only a catalog key and resolved fields, never the raw conversation.
    report=re.fullmatch(r"(?:we|i) (?:just )?(?:changed|replaced|swapped out) (?:the |our )?(?:hvac |air )?filter(?: (today|yesterday|\d{4}-\d\d-\d\d))?(?: at (?:the )?(home|rental|rental property))?",t)
    if report:
        state=dict(kind='completion',task='the filter replacement',topic='filters')
        if report[1]:
            state['day']=prop.day(agent,report[1],past=True).isoformat()
        if report[2]:
            state['place']=prop.property_id(report[2])
        return state
    if not re.match(r"^(?:we|i) (?:should|need to|ought to|have to|want to|would like to|might want to) |^let's ",t):
        return None
    for topic,(task,category,work) in TASKS.items():
        subject=r"(?:the |our )?"+(r"(?:hvac |air )?filters?" if topic=='filters' else topic)
        if re.search(r"\b(?:(?:"+work+r") "+subject+r"|(?:get|have) "+subject+r" (?:"+work+r")(?:ed|d))\b",t):
            state=dict(kind='reminder',topic=topic,task=task)
            import upgrade
            place=upgrade.prop(t)
            if place in LABEL:
                state['place']=place
            if re.search(r'\bbefore spring\b',t):
                state['season']='before spring'
            if not re.search(r"\b(?:before|after|by|around|or|unless|if|every)\b",t):
                fields,_=cv.extract(agent,t)
                if fields['date']:
                    state['day']=fields['date']
                if fields['time']:
                    state['clock']=fields['time']
            return state

def history(db,s):
    _,category,verbs=TASKS[s['topic']]
    lines=[]
    for place in (['home','rental'] if s.get('place') in (None,'both') else [s['place']]):
        entries=db.execute('SELECT v.day,v.work FROM visits_16 v JOIN assets_16 a ON a.id=v.asset WHERE a.property=? AND a.category=? ORDER BY v.day DESC',(place,category))
        days=[day for day,work in entries if re.search(r'\b(?:'+verbs+r')(?:ed|d|ing)?\b',work,re.I)]
        rule={'filters':'filter','dryer vent':'dryer-vent'}.get(s['topic'])
        if rule:
            days += [row[0] for row in db.execute('SELECT m.last_done FROM plans_16 p JOIN assets_16 a ON a.id=p.asset JOIN maintenance_10 m ON m.id=p.maintenance WHERE p.rule=? AND a.property=? AND m.last_done IS NOT NULL',(rule,place))]
        lines.append(LABEL[place].capitalize()+(' — latest matching record '+max(days) if days else ' — no matching service date on file'))
    return '. '.join(lines)+'.'

def ask_for(s):
    if not s.get('place'):
        return 'Was that at home or at the rental?' if s['kind']=='completion' else 'For home, the rental, or both?'
    if s['kind']=='completion':
        return 'When did you replace it?' if not s.get('day') else 'Tell me if the date or property needs changing.'
    if s.get('day'):
        return 'What would you like to adjust?'
    if s.get('season'):
        return 'What date would you like a reminder before spring?'
    return 'When should I remind you?'

def chore_preview(agent,db,scope,s):
    if not s.get('place'):
        return ('For the filter replacement, was that at home or at the rental?' if s['kind']=='completion'
                else f"To {s['task']}, are you thinking home, the rental, or both?")
    if not s.get('day'):
        if s.get('season') and s['kind']=='reminder':
            today=agent.now().date()
            suggestion=dt.date(today.year,2,15)
            if today>=dt.date(today.year,3,1):
                suggestion=suggestion.replace(year=today.year+1)
            if suggestion>today:
                s['suggested_day']=suggestion.isoformat()
                return history(db,s)+' How about '+dayname(s['suggested_day'])+' for a reminder before spring?'
        return history(db,s)+' '+ask_for(s)
    when=dt.date.fromisoformat(s['day'])
    if s['kind']=='completion':
        which=s['place']
        if which=='both':
            return 'Let’s go one property at a time. Which one first?'
        rows=db.execute("""SELECT m.id,m.title,m.interval_n,m.unit,m.last_done,m.state FROM plans_16 p
             JOIN maintenance_10 m ON m.id=p.maintenance JOIN assets_16 a ON a.id=p.asset
             WHERE p.rule='filter' AND a.property=?""",(which,)).fetchall()
        if not rows:
            return f"I don’t see an approved filter plan for {LABEL[which]}. I haven’t recorded anything."
        if len(rows)!=1:
            return "There’s more than one filter plan. Use the plan number to record this safely."
        ident,title,n,unit,last,status=rows[0]
        if status!='active' or last and last>=s['day'] or db.execute("SELECT 1 FROM cases_16 WHERE maintenance=? AND state NOT IN ('canceled','closed')",(ident,)).fetchone():
            return 'That plan needs review before another completion. No changes made.'
        next_day=household.next_date(when,n,unit)
        return prop.propose(db,scope,f"Record service for plan #{ident} {when}",
                   f"Record {title} as done on {when}? The next check would be {next_day}.")
    if when<agent.now().date():
        return 'That day has passed. What future date works?'
    places=['home','rental'] if s['place']=='both' else [s['place']]
    actions=[cv.action(agent,'add_task',title=s['task'].capitalize()+' at '+LABEL[p],date=s['day'],
                       time=s.get('clock') or agent.CFG.get('default_reminder_time','09:00')) for p in places]
    plans=dialog.checked(agent,db,actions)
    token=dialog.put(db,scope,dict(kind='write',actions=actions,plans=plans))
    at=agent.clock(isoparse(plans[0]['alarm_time']).astimezone(agent.ZONE))
    count="two reminders, one for each property" if len(places)==2 else 'a reminder for '+LABEL[places[0]]
    return f"Set {count} to {s['task']} on {dayname(s['day'])} at {at}? Reply Confirm change {token} or adjust the details."

def chore(agent,db,scope,s,t):
    if re.match(r'^(?:schedule|book|add|create|remind (?:me|us) to|delete|cancel|mark|remember|record|confirm|show my|list)\b',t):
        return None
    if t in ('yes','sounds good','that works','that works for me','that day works','sure','ok') and s.get('suggested_day') and not s.get('day'):
        s['day']=s.pop('suggested_day')
        return chore_preview(agent,db,scope,s)
    if s['topic']=='filters' and re.fullmatch(r"(?:(?:what|which) size(?: .*)?|what are the dimensions|how big is it)",t):
        import records12
        import upgrade
        place=upgrade.prop(t) or s.get('place')
        if not place:
            return 'Which filter size should I check, home or rental? I still have your draft.'
        allowed={prop.LABELS[key].casefold()+': hvac filter size' for key in (['home','rental'] if place=='both' else [place])}
        matches=[row[1]+': '+row[2] for row in records12.visible_facts(db,scope) if row[1].casefold() in allowed]
        answer='\n'.join(matches) if matches else 'I don’t have a saved filter size for '+LABEL[place]+'.'
        return answer+' I still have your draft. Say “show the draft” to review it.'
    if t in ('show the draft','show my draft','review it'):
        return chore_preview(agent,db,scope,s)
    val=re.sub(r"^(?:actually,? |no,? |let's do |let's go with )?(?:only |just |at |for )?(?:the )?",'',t)
    val=re.sub(r"(?: for now| actually| please| instead| only| then)+$",'',val)
    choice=re.fullmatch(r"(home|both|both properties|both houses|main residence|rental(?: property| house)?)(?:,? (?:on )?(.+))?",val)
    if choice:
        s['place']='both' if choice[1].startswith('both') else prop.property_id(choice[1])
        if not choice[2]:
            return chore_preview(agent,db,scope,s)
        val=choice[2]
    if val in ('other one','other property','other house') and s.get('place') in ('home','rental'):
        s['place']='rental' if s['place']=='home' else 'home'
        return chore_preview(agent,db,scope,s)
    if re.fullmatch(r"(?:when (?:did we|was|were).+|what about (?:the )?(?:last time|history)|show (?:me )?(?:the )?history)",t):
        return history(db,s)+' '+ask_for(s)
    if val in ('what did we decide','where were we','what are we doing','what was that'):
        return recap(agent,s)
    val=re.sub(r"^(?:make (?:it|that) |how about |what about |remind me (?:on )?|on )",'',val)
    if re.search(r'\b(?:yesterday|today|tomorrow)\b',val) or cv.DATE.search(val) or cv.SINGLE.search(val):
        try:
            fields,spans=cv.extract(agent,val)
        except ValueError as exc:
            # Only a future reminder can roll a past named month into next year.
            match=re.search(r'\b(?:'+cv.MONTH+r')\s+\d{1,2}(?:st|nd|rd|th)?\b',val)
            if not match or s['kind']!='reminder' or 'past this year' not in str(exc):
                raise
            val=val[:match.end()]+' '+str(agent.now().year+1)+val[match.end():]
            fields,spans=cv.extract(agent,val)
        if cv.clean_title(val,spans) or fields['duration'] or s['kind']=='completion' and fields['time']:
            return 'I’m still working on '+s['task']+'. Please give one date without extra conditions.'
        if fields['date']:
            if s['kind']=='completion':
                prop.day(agent,fields['date'],past=True)
            s['day']=fields['date']
        if fields['time']:
            s['clock']=fields['time']
        return chore_preview(agent,db,scope,s)
    if re.match(r"^(?:did we|have we|do we|what do|could you check|can you check|how long|has it|where did|is there|remind me what)\b",t) and not SENSITIVE.search(t):
        view=read_hint(agent,s['kind'],t)
        if view=='history':
            return history(db,s)+' '+ask_for(s)
        if view=='recap':
            return recap(agent,s)
        return 'I still have the draft for '+s['task']+'. '+ask_for(s)
    if choice or t in ('yes','ok','sure','go ahead'):
        return chore_preview(agent,db,scope,s)
    return None

def route(agent,db,scope,msg):
    """Called before legacy interpretation. None hands a fresh turn to RC4."""
    if not dialog.authorized(agent,scope) or not db.execute("SELECT 1 FROM sqlite_master WHERE name='draft_17'").fetchone():
        return None
    t=' '.join(msg.lower().replace('’',"'").split()).rstrip(' .!?')
    manual = Manuals(agent,db,scope).route(msg.strip())
    if manual is not None:
        return manual
    state=recent(db,scope)
    if not state and db.execute("SELECT 1 FROM draft_17 WHERE scope=?",(scope,)).fetchone():
        forget(db,scope)
        with db:
            db.execute("DELETE FROM context_v2 WHERE scope=?",(scope,))
    if state and state['kind']=='event' and '?' in msg and not re.match(r'^(?:please |could you |would you |will you |can you |show |schedule |remind )',t) and cv.SINGLE.search(t) and not t.startswith(('what about','how about')):
        retire(db,scope)
        return "I haven’t moved "+state['title']+"."
    if re.fullmatch(r'(?:confirm|cancel) (?:change|property) [a-f0-9]{6}',t):
        if state and db.execute("SELECT 1 FROM dialogue_163 WHERE scope=? AND token=? UNION ALL SELECT 1 FROM proposals_16 WHERE scope=? AND token=?",(scope,t[-6:],scope,t[-6:])).fetchone():
            forget(db,scope)
        return None
    if state and t in CANCEL:
        retire(db,scope)
        forget(db,scope)
        with db:
            db.execute("DELETE FROM context_v2 WHERE scope=?",(scope,))
        return 'Canceled the draft. No changes made.'
    if not state and cv.pending_get(db,scope) and SAFE_READ.match(t):
        pending=cv.pending_get(db,scope)
        if pending.get('action')=='create_event' and not dialog.SECRET.search(pending['title']):
            save(db,scope,dict(kind='unfinished',action=pending,paused=True))
        cv.pending_clear(db,scope)
        with db:
            db.execute("DELETE FROM context_v2 WHERE scope=?",(scope,))
        return None
    if not state and (cv.pending_get(db,scope) or db.execute("SELECT 1 FROM dialogue_163 WHERE scope=?",(scope,)).fetchone()):
        return None
    if dialog.SECRET.search(t) or len(msg)>1200:
        if state:
            retire(db,scope)
            forget(db,scope)
            return "Please keep credentials out of chat and use a short request. No changes made."
        return None
    try:
        new=start_chore(agent,t)
        if new:
            retire(db,scope)
            with db:
                db.execute("DELETE FROM context_v2 WHERE scope=?",(scope,))
            save(db,scope,new)
            return chore_preview(agent,db,scope,new)
        if not state:
            return None
        if SAFE_READ.match(t):
            retire(db,scope)
            state.pop('choices',None)
            state['paused']=True
            save(db,scope,state)
            return None
        if state.get('paused'):
            if t in ('back to that','where were we','resume','back to the reminder','back to the event'):
                state.pop('paused')
                if state['kind']=='unfinished':
                    forget(db,scope)
                    action=state['action']
                    from intent164 import clarify_time
                    return clarify_time(agent,db,scope,action,'time' if action.get('date') else 'date')
                save(db,scope,state)
                return recap(agent,state)
            if cv.SINGLE.match(t) or cv.DATE.match(t) or t in ('home','rental','both'):
                return 'We switched topics. Say “back to that” to resume the draft. No changes made.'
            if state['kind']=='unfinished':
                forget(db,scope)
                return None
        # Any new turn invalidates the old approval, even when only revising one field.
        retire(db,scope)
        handler=event if state['kind']=='event' else chore
        reply=handler(agent,db,scope,state,t)
        if reply is not None:
            save(db,scope,state)
            return reply
        forget(db,scope)
    except (ValueError,OverflowError,RuntimeError,KeyError,TypeError) as exc:
        retire(db,scope)
        return 'I couldn’t verify those details. No changes made. '+(str(exc) if isinstance(exc,ValueError) else 'Please check the saved item.')
    return None


# Manual content stays in the private database and never enters an inference prompt.
import uuid
import subprocess
import shutil

KINDS = 'oven microwave freezer stove range cooktop humidifier dehumidifier toaster boiler generator'.split()
KINDS += ['air purifier', 'coffee maker', 'ice maker', 'robot vacuum', 'air fryer',
          'garbage disposal', 'vacuum cleaner', 'espresso machine', 'portable power station']
ALIASES = {'washer': 'washing machine', 'fridge': 'refrigerator', 'hot water heater': 'water heater'}
CARE = re.compile(r'\b(?:every|monthly|weekly|daily|annually|yearly|each|after \d+|once a|twice a)\b', re.I)
ACTION = re.compile(r'\b(?:clean|replace|change|inspect|flush|check|service|descale|rinse|empty|lubricate)\w*', re.I)


def contains(text, word):
    return bool(re.search(r'(?<!\w)' + re.escape(word) + r'(?!\w)', text, re.I))


def pages(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 25000000:
        raise ValueError('Use a regular local file under 25 MB.')
    if path.suffix.lower() == '.pdf':
        tool = shutil.which('pdftotext')
        if not tool:
            raise ValueError('PDF import needs Poppler (pdftotext). You can also export as TXT.')
        import tempfile
        with tempfile.TemporaryFile() as out:
            subprocess.run([tool, '-enc', 'UTF-8', str(path), '-'], stdout=out,
                           stderr=subprocess.DEVNULL, check=True, timeout=30)
            out.seek(0)
            raw = out.read(4000001)
    else:
        with path.open('rb') as stream:
            raw = stream.read(4000001)
    if len(raw) > 4000000:
        raise ValueError('Extracted text exceeds 4 MB. Split the document first.')
    for number, page in enumerate(raw.decode('utf-8-sig').split('\f'), 1):
        body = ' '.join(''.join(c if c.isprintable() else ' ' for c in page).split())
        if body:
            yield number, body


def snippets(body):
    for sentence in re.split(r'(?<=[.!?])\s+', body):
        for start in range(0, len(sentence), 385):
            yield ('…' if start else '') + sentence[start:start+460] + ('…' if len(sentence)>start+460 else '')


class Manuals:
    def __init__(self, agent, db, scope):
        self.agent, self.db, self.scope = agent, db, scope
        db.execute("CREATE TEMP TABLE IF NOT EXISTS appliance_offer(scope TEXT PRIMARY KEY,kind TEXT,location TEXT,expires REAL)")
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS manuals_18(asset INTEGER,source TEXT,page INTEGER,body TEXT,PRIMARY KEY(asset,source,page))')

    def track(self, asset, text):
        """Only a user-specified schedule may reach the existing reminder adapter."""
        import records12
        import upgrade
        match = re.fullmatch(r'([\w -]{3,65}) every ([1-9]\d{0,2}) (day|week|month|year)s? starting (\d{4}-\d\d-\d\d)',text,re.I)
        if not match or int(match[2])>365:
            return 'Example: /track-care #1 Clean filter every 3 months starting 2030-01-01'
        action,n,unit,date = match.groups()
        unit = unit.lower()+'s'
        db = self.db
        location,label = db.execute('SELECT property,label FROM assets_16 WHERE id=?',(asset,)).fetchone()
        title = f'{prop.LABELS[location]}: {label} #{asset} — {prop.clean(action)}'
        try:
            due = dt.date.fromisoformat(date)
            household.next_date(due,int(n),unit)
        except (ValueError,OverflowError):
            return 'Check the starting date and interval.'
        if due < self.agent.now().date():
            return 'Choose today or a future start date.'
        if upgrade.exact_or_scoped(title,db.execute('SELECT id,title FROM maintenance_10').fetchall()):
            return 'Similar schedule already exists. Show maintenance to review.'
        with db:
            key = db.execute("INSERT INTO maintenance_10(title,interval_n,unit,next_due,state) VALUES(?,?,?,?,'writing')",
                             (title,int(n),unit,date)).lastrowid
            records12.put(db,'maintenance',key,title,self.scope)
        if not household.maintenance_reminder(self.agent,db,key,title,date):
            return 'Reminder unverified. Review your reminders before retrying.'
        return f'Tracking {title} every {n} {unit}. First due {date}.'

    def care(self, asset=None):
        lines = []
        for i, label, source, page, body in self.db.execute(
                'SELECT a.id,a.label,m.source,m.page,m.body FROM manuals_18 m JOIN assets_16 a ON a.id=m.asset WHERE (? IS NULL OR a.id=?) ORDER BY a.id,m.source,m.page', (asset, asset)):
            for s in snippets(body):
                if CARE.search(s) and ACTION.search(s) and not source.startswith('Household note ') and source!='Model':
                    lines.append(f'#{i} {label} · {source} p.{page} — “{s}”')
                    if len(lines) == 8:
                        break
            if len(lines) == 8:
                break
        return '\n'.join(['Possible maintenance intervals to review (nothing scheduled)', *lines]) if lines else ''

    def route(self, msg):
        import property16 as prop
        import conversation17 as cv
        db = self.db
        scope = self.scope
        pending = db.execute("SELECT kind,location,expires FROM appliance_offer WHERE scope=?",(scope,)).fetchone()
        if pending:
            with db:
                db.execute("DELETE FROM appliance_offer WHERE scope=?",(scope,))
        low = msg.casefold().rstrip(' .?!')
        if pending and low in ('no','no thanks','cancel','never mind'):
            return 'Okay, nothing added.'
        if pending and low in ('yes','yes please','yes add it','add it','yes, add it'):
            kind, location, expires = pending
            if time.monotonic() > expires:
                return 'That question expired. Ask about the appliance again.'
            if kind in prop.CATEGORIES:
                answer = prop.add_asset(self.agent, db, scope, location, kind, kind)
                answer = answer.split('\nNo applicable maintenance recommendations')[0]
            else:
                with db:
                    db.execute('INSERT OR IGNORE INTO assets_16(property,category,label) VALUES(?,?,?)',
                               (location,kind,kind))
                    i = db.execute('SELECT id FROM assets_16 WHERE property=? AND category=? AND label=?',
                                   (location,kind,kind)).fetchone()[0]
                    prop.audit(self.agent,db,scope,'asset',i,{'category':kind,'property':location})
                answer = f'Asset #{i} — {kind}.'
            return answer + '\nWhat brand and model? Enter /model #NUMBER BRAND MODEL.'
        command = low.startswith(('/model','/manual','/remove-manual','/note','/track-care'))
        if low in ('weekly briefing','week ahead','weekly summary'):
            care = self.care()
            return household.briefing(self.agent,db)+'\n'+care if care else None
        if not command and re.match(r'^(?:my|our|the) ',low) and re.search(r"\b(?:leaking|broken|won.t|isn.t|wont|error|noisy|stopped|not working)\b",low):
            low = 'help ' + low
        if not command and low not in ('show appliance care','show appliances') and (
                not re.match(r'^(?:how|what|when|where|why|which|can|does|do|is|should|tell me|show me|help|manual|appliance)\b', low)
                or re.search(r'\b(?:pay|cost|paid|receipt|both houses|calendar|appointment|reminders?|tasks?|email|schedule|remind|service history|saved facts|serviced|repaired)\b',low)):
            return None
        assets = db.execute('SELECT id,property,category,label FROM assets_16').fetchall()
        names = {k:k for k in prop.CATEGORIES + KINDS}
        names.update(prop.ALIASES)
        names.update(ALIASES)
        kinds = {v for k,v in names.items() if contains(low,k)}
        location = 'rental' if contains(low,'rental') else 'home' if contains(low,'main residence') else None
        available = [a for a in assets if not location or a[1]==location]
        labels = [a for a in available if len(a[3])>2 and contains(low,a[3]) and a[3].lower() not in names]
        ident = re.search(r'\b(?:asset|appliance) #?(\d{1,9})\b',low)
        matches = labels or [a for a in available if a[2] in kinds]
        if ident:
            matches = [a for a in available if str(a[0])==ident[1]]
        if not command and not ident and kinds and not matches and kinds <= {'gutters','roof','well','outdoor plumbing','irrigation'}:
            return None
        if not command and not ident and not kinds and not matches and re.match(r'^appliance [\w -]{2,40}$',low):
            kinds = {prop.clean(low[10:])}
        if not (command or kinds or matches or ident or low in ('show appliance care','show appliances')):
            return None
        cv.retire(db,scope)
        cv.forget(db,scope)
        if low == 'show appliances':
            return prop.inventory(db)
        if low == 'show appliance care':
            return self.care() or 'No clear intervals found in saved documents.'
        if command:
            m = re.fullmatch(r'/(model|manual|remove-manual|note|track-care) #?(\d{1,9}) (.+)',msg,re.I)
            if not m or not any(str(a[0])==m[2] for a in assets):
                return 'Use /model #1 Brand Model, /manual #1 filename.pdf, /note #1 text or /remove-manual #1 filename.pdf with a listed asset number.'
            op, i, value = m[1].lower(), int(m[2]), m[3].strip()
            if op == 'track-care':
                return self.track(i,value)
            if op == 'remove-manual':
                with db:
                    removed = db.execute('DELETE FROM manuals_18 WHERE asset=? AND source=?',(i,value)).rowcount
                return 'Removed saved text.' if removed else 'No such document.'
            if op in ('model','note'):
                source = 'Model' if op=='model' else 'Household note ' + uuid.uuid4().hex[:6]
                data = [(1,prop.clean(value))]
                if op=='model' and db.execute("SELECT 1 FROM manuals_18 WHERE asset=? AND source='Model' AND body!=? AND EXISTS(SELECT 1 FROM manuals_18 WHERE asset=? AND source!='Model')",(i,value,i)).fetchone():
                    return 'Remove existing documents and notes before changing the model.'
            else:
                folder = self.agent.ROOT / 'manuals'
                if folder.is_symlink() or not re.fullmatch(r'[\w ()-][\w .()-]{0,110}\.(pdf|txt|md)',value,re.I):
                    return 'Use a simple PDF, TXT or MD filename without a path.'
                folder.mkdir(mode=0o700,exist_ok=True)
                if not (folder/value).exists():
                    return 'Place the matching document in the private data folder under manuals and repeat this command.'
                try:
                    data = list(pages(folder/value))
                except (ValueError, OSError, subprocess.SubprocessError) as exc:
                    return str(exc) if type(exc) is ValueError else 'Could not read this file. Try UTF-8 text.'
                if not data:
                    return 'No searchable text found. Export with OCR first.'
                source = value
            with db:
                db.execute('DELETE FROM manuals_18 WHERE asset=? AND source=?',(i,source))
                db.executemany('INSERT INTO manuals_18 VALUES(?,?,?,?)',((i,source,n,b) for n,b in data))
            return f'Saved {source} for #{i}. ' + (self.care(i) if op!='model' else f'Use /manual #{i} filename.pdf for a matching manual or support document.')
        if (len(kinds)>1 or labels and kinds and not all(a[2] in kinds for a in labels)) and not ident:
            return 'Which appliance should I check first?'
        if not matches:
            if not ident and re.search(r'\b(size|dimensions?|model|installed)\b',low):
                import records12
                if any(any(contains(key,k) for k in kinds) for _,key,_,_ in records12.visible_facts(db,scope)):
                    return None
            if ident or not kinds:
                return 'Check the number with “show appliances”.'
            kind = next(iter(kinds))
            with db:
                db.execute("INSERT OR REPLACE INTO appliance_offer VALUES(?,?,?,?)",(scope,kind,location or 'home',time.monotonic()+300))
            return f'I don’t have a {kind} at {prop.LABELS[location or "home"]}. Add it to your appliances?'
        if len(matches)>1:
            return 'Which one? Repeat your question with appliance # and its number.\n' + '\n'.join(
                f'#{i} {prop.LABELS[p]} — {label}' for i,p,_,label in matches)
        i,p,kind,label = matches[0]
        title = f'#{i} {prop.LABELS[p]} — {label}'
        stop = set('a an about appliance asset at are be can do does for from get have how i in is it me my of on our should tell that the this to what when where which why with manual show please often'.split())
        terms = set(re.findall(r'\w+',low))-stop-set(label.lower().split())-set(kind.split())-set(names)-{str(i)}
        if terms & {'maintenance','maintain','care'}:
            terms.update(['clean','replace','inspect','service','check','descale'])
        hits, sources = [], set()
        for source,n,body in db.execute('SELECT source,page,body FROM manuals_18 WHERE asset=? ORDER BY source,page',(i,)):
            if source=='Model':
                title += ' · ' + body
                continue
            sources.add(source)
            for s in snippets(body):
                words = re.findall(r'\w+',s.casefold())
                score = sum(any(w==t or len(t)>=4 and w.startswith(t) for w in words) for t in terms)
                if score and all(contains(s,t) for t in terms if len(t)>1 and any(c.isdigit() for c in t)):
                    hits.append((score,f'{source} p.{n} — “{s}”'))
                    hits.sort(key=lambda x:-x[0])
                    del hits[3:]
        import records12
        if len([a for a in assets if a[2]==kind])==1:
            for _,key,value,_ in records12.visible_facts(db,scope):
                if records12.property_from_title(key) in (p,"shared") and (contains(key,kind) or contains(key,label)):
                    if not terms or any(contains(key+' '+value,t) for t in terms):
                        hits.append((1,'Saved fact — '+key+': '+value))
        codes = [t for t in terms if any(c.isdigit() for c in t) and len(t)>1]
        if codes:
            hits = [h for h in hits if all(contains(h[1].split(' — ',1)[-1],code) for code in codes)]
        if hits:
            return '\n'.join([title,'Matching passages — check the surrounding instructions before acting.',*(h[1] for h in hits)])
        if sources:
            return title + '\nNo specific passage matched. Saved sources: ' + ', '.join(sorted(sources))
        return title + f'\nNo manual saved. Set /model #{i} Brand Model and add a matching document with /manual #{i} filename.pdf.'
