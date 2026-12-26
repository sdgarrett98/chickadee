"""Single-user, persistent calendar and task adapter. No device integrations."""
import datetime as dt
import json
import sqlite3
import uuid
from contextlib import closing


def adapter(path):
    def request(op, **fields):
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS local_items(id TEXT PRIMARY KEY, kind TEXT, body TEXT)")
            calendar = fields['calendar']
            if op in ('events', 'tasks'):
                items = []
                for (body,) in db.execute('SELECT body FROM local_items WHERE kind=?', (op,)):
                    item = json.loads(body)
                    if item['calendar'] != calendar:
                        continue
                    if op == 'events':
                        parse = dt.datetime.fromisoformat
                        if parse(item['start']) >= parse(fields['end']) or parse(item['end']) <= parse(fields['start']):
                            continue
                    elif item['completed']:
                        continue
                    items.append(item)
                return {'items': sorted(items, key=lambda x: x.get('start') or x.get('date') or '9999')}
            if fields.get('recurrence'):
                raise ValueError('Recurring calendar entries are unavailable locally.')
            if op in ('create_event', 'add_task'):
                ident = uuid.uuid4().hex
                kind = 'events' if op == 'create_event' else 'tasks'
                item = dict(fields, id=ident, completed=False, restricted=False,
                            alarm_count=int(bool(fields.get('alarm_time'))))
                db.execute('INSERT INTO local_items VALUES(?,?,?)', (ident, kind, json.dumps(item)))
            else:
                ident = fields['id']
                row = db.execute('SELECT kind,body FROM local_items WHERE id=?', (ident,)).fetchone()
                if not row:
                    raise ValueError('Missing local record')
                kind, body = row
                item = json.loads(body)
                if item['calendar'] != calendar or kind != ('events' if op.endswith('event') else 'tasks'):
                    raise ValueError('Incorrect collection')
                if op == 'task_state':
                    return item
                if op in ('delete_event', 'undo_created_event', 'delete_task'):
                    db.execute('DELETE FROM local_items WHERE id=?', (ident,))
                    return {'ok': True, 'id': ident}
                if op == 'update_event':
                    item.update(start=fields['start'], end=fields['end'])
                elif op in ('complete_task', 'reopen_task'):
                    item['completed'] = op == 'complete_task'
                elif op == 'rename_task':
                    item['title'] = fields['new_title']
                elif op == 'reschedule_task':
                    item.update(date=fields.get('date'), alarm_time=fields.get('alarm_time'),
                                alarm_count=int(bool(fields.get('alarm_time'))))
                else:
                    raise ValueError('Unsupported local operation')
                db.execute('UPDATE local_items SET body=? WHERE id=?', (json.dumps(item), ident))
            return {'ok': True, 'id': ident}
    return request


def run(agent):
    import inference13
    import logging
    logging.disable(logging.WARNING)

    def offline(*args, **kwargs):
        raise TimeoutError('Offline')

    def granite(payload, timeout):
        import http.client
        if payload.get('model') != 'granite4:3b':
            raise ValueError('Unexpected model')
        client = http.client.HTTPConnection('127.0.0.1', 11434, timeout=timeout)
        try:
            client.request('POST', '/api/chat', json.dumps(payload), {'Content-Type': 'application/json'})
            response = client.getresponse()
            if response.status != 200:
                raise ValueError('Check local Ollama')
            result = json.loads(response.read(1000000))
            if result.get('done_reason') != 'stop':
                raise ValueError('Incomplete response')
            return json.loads(result['message']['content'])
        finally:
            client.close()

    inference13.chat = granite if agent.CFG.get('ollama') is True else offline
    agent._apple_raw = adapter(agent.ROOT / 'state.db')
    print('Chickadee • local records only • no alarms, sync or messaging')
    print('Try “Schedule lunch tomorrow at noon”, “Show my calendar”, help or /exit.')
    with closing(agent.connect()) as db:
        while True:
            try:
                question = input('You > ').strip()
                if question == '/exit':
                    break
                if question:
                    print(agent.handle(db, 'terminal', question))
            except (EOFError, KeyboardInterrupt):
                break
            except Exception:
                db.rollback()
                print('Could not finish. Check your local entries before trying again.')
