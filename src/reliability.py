"""Conservative intent checks and local catalog grounding; no external writes."""
import re

MUTATIONS={'update_event','delete_event','complete_task','rename_task','reschedule_task','delete_task'}

def domain_hint(text):
    if re.search(r'\b(due|deadline|reminder|task|project list|projects)\b',text,re.I): return 'task'
    if re.search(r'\b(calendar|event|appointment|meeting|haircut|dinner|lunch)\b',text,re.I): return 'event'
    return None

def followup(text):
    return bool(re.match(r'^\s*(actually|instead|make it|move it|change it|extend it|give us another|push it|reschedule it)\b',text,re.I))

def mutation_request(text):
    return bool(re.search(r'\b(move|reschedule|postpone|extend|rename|delete|remove|cancel|change|push|complete|finish|due|deadline|cross off|check off)\b',text,re.I) or followup(text))

def tokens(text):
    return set(re.findall(r'[a-z0-9]+',text.casefold()))-{'the','a','an','our','my','to','for','event','task','reminder','appointment','project','it'}

def candidates(text,items):
    words=tokens(text)
    return sorted([x for x in items if tokens(x['title']) & words],key=lambda x:len(tokens(x['title']) & words),reverse=True)[:8]

def check(text,actions,context):
    # Multi-action requests must remain model-routed; never apply whole-message hints to each action.
    if len(actions)!=1: return actions
    a=actions[0]; op=a['action']; hint=domain_hint(text)
    if op=='clarify': return actions
    if followup(text):
        previous=(context or {}).get('last_successful_action',{})
        if previous.get('op') in ('create_event','update_event'):
            if op!='update_event': raise ValueError('Follow-up must update the prior event')
        elif not hint and not previous: raise ValueError('No recent item to change')
    if mutation_request(text) and re.match(r'^\s*(move|reschedule|postpone|extend|rename|delete|remove|cancel|change|make|push|actually)\b',text,re.I):
        if op in ('create_event','add_task','list_tasks','list_events'): raise ValueError('Change request cannot create or list items')
        if hint=='event' and op in ('reschedule_task','rename_task','delete_task','complete_task'): raise ValueError('Calendar change classified as task')
        if hint=='task' and op in ('update_event','delete_event'): raise ValueError('Task change classified as event')
    return actions

def validate_target(message, action, context):
    """Reject an inferred existing item if grounded candidates contradict it."""
    if action['action'] not in MUTATIONS or not context: return
    catalog=context.get('matching_items',[])
    title=action.get('title') or ''
    if followup(message) and context.get('last_successful_action',{}).get('title')==title:
        return
    if not catalog: return
    relevant=[x for x in catalog if title and (title.casefold() in x['title'].casefold() or x['title'].casefold() in title.casefold())]
    kind='events' if action['action'].endswith('_event') else 'tasks'
    if not relevant or not any(x['kind']==kind for x in relevant):
        raise ValueError('Proposed change does not match the household items found')
    if not domain_hint(message) and len({x['kind'] for x in relevant})>1:
        raise ValueError('Specify whether the change is to a calendar event or a task')
