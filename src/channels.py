"""Telegram long polling and loopback-only private chat. Shared single worker."""
import urllib.parse
import base64, getpass, hmac, http.server, json, logging, os, pathlib, re, secrets, subprocess, threading, time, urllib.request, uuid
import household as h
import conversation12 as cv
def tg_allowed(agent,chat,sender):
    return str(sender) in [str(x) for x in agent.CFG.get('telegram',{}).get('allowed_chats',{}).get(str(chat),[])]

def accept_update(agent,db,update):
    uid=update.get('update_id')
    if 'callback_query' in update and type(uid)==int:
        return
    m=update.get('message',{}); chat=m.get('chat',{}); sender=m.get('from',{}); text=m.get('text')
    if type(uid)!=int: return
    with db:
        if tg_allowed(agent,chat.get('id'),sender.get('id')) and not sender.get('is_bot') and isinstance(text,str) and 0<len(text)<=4000:
            # Group chats require explicit addressing, private chats do not.
            if chat.get('type')=='private' or text.lower().startswith('@home '):
                body=text[6:].strip() if text.lower().startswith('@home ') else text.strip()
                if body and not body.startswith('__button11__'):
                    h.enqueue(db,'telegram',uid,f'telegram:{chat["id"]}:{sender["id"]}',chat['id'],body)
                    cv.stamp(db,'telegram',uid,m.get('date'))
        h.setmeta(db,'telegram_offset',max(int(h.meta(db,'telegram_offset','0')),uid+1))

def recover(db):
    with db:
        db.execute("UPDATE channel_queue_10 SET state='reply',reply='I was interrupted. Some changes may have been applied; check your apps before retrying.' WHERE state='processing'")
        db.execute("UPDATE channel_queue_10 SET state='send_uncertain' WHERE state='sending'")
        db.execute("UPDATE maintenance_10 SET state='uncertain' WHERE state IN ('writing','completing')")
        db.execute("UPDATE mail_10 SET state='uncertain' WHERE state='writing'")
        db.execute("UPDATE mail_actions_10 SET state='uncertain' WHERE state='writing'")
        db.execute("UPDATE delivery_10 SET state='uncertain' WHERE state='sending'")
        db.execute("UPDATE proposals_11 SET state='uncertain' WHERE state='writing'")
        db.execute("UPDATE uploads_11 SET state='review' WHERE state='processing'")

def process_one(agent,db):
    row=db.execute("SELECT id,channel,scope,destination,body,state,reply,external_id FROM channel_queue_10 WHERE state IN ('queued','reply') ORDER BY id LIMIT 1").fetchone()
    if not row: return False
    ident,channel,scope,dest,body,state,reply,external=row
    authorized=(channel=='telegram' and agent.CFG.get('telegram',{}).get('enabled') and tg_allowed(agent,dest,scope.rsplit(':',1)[-1])) or (channel=='web' and agent.CFG.get('web',{}).get('enabled') and scope=='web:household')
    if not authorized:
        with db: db.execute("UPDATE channel_queue_10 SET state='revoked' WHERE id=?",(ident,))
        return True
    if state=='queued':
        with db: db.execute("UPDATE channel_queue_10 SET state='processing' WHERE id=?",(ident,))
        import live_email15
        live_email15.reset_request()
        try: reply=cv.queued_handle(agent,db,scope,body,channel,external)
        except Exception: logging.exception('Channel request failed'); reply='I couldn’t finish that request. Check your apps before retrying.'
        if live_email15.used() and channel=='web':live_email15.web_store(ident,reply)
        with db: db.execute("UPDATE channel_queue_10 SET state='reply',reply=? WHERE id=?",(live_email15.PLACEHOLDER if live_email15.used() else reply,ident))
    if channel=='web':
        with db: db.execute("UPDATE channel_queue_10 SET state='done' WHERE id=?",(ident,))
        return True
    with db: db.execute("UPDATE channel_queue_10 SET state='sending' WHERE id=?",(ident,))
    try:
        send(agent,channel,dest,reply); state='done'
    except Exception: state='send_uncertain'; logging.warning('Telegram reply could not be verified')
    with db: db.execute('UPDATE channel_queue_10 SET state=? WHERE id=?',(state,ident))
    return True


def send(*args):
    raise RuntimeError('Delivery is disabled')
