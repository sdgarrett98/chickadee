"""Additive property and visibility metadata. Existing title/ID mappings are retained."""
import re

def init(db):
    db.execute('CREATE TABLE IF NOT EXISTS properties_12(id TEXT PRIMARY KEY,label TEXT NOT NULL)')
    db.executemany('INSERT OR IGNORE INTO properties_12 VALUES(?,?)',[('home','Main residence'),('rental','Rental property'),('shared','Shared')])
    db.execute('CREATE TABLE IF NOT EXISTS record_meta_12(kind TEXT, item INTEGER, property TEXT REFERENCES properties_12(id), visibility TEXT NOT NULL, PRIMARY KEY(kind,item))')
    # Only explicit pre-existing prefixes can be migrated safely. Unscoped facts stay shared by property, not visibility.
    for kind,table,key,actor in [('fact','facts_10','key','actor'),('maintenance','maintenance_10','title',None)]:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():continue
        for ident,title,source in db.execute(f'SELECT id,{key},{actor or "NULL"} FROM {table} WHERE id NOT IN (SELECT item FROM record_meta_12 WHERE kind=?)',(kind,)):
            property=property_from_title(title)
            vis='shared' if kind=='maintenance' or source and (source.startswith('telegram:') or re.match(r'^\d+:',source)) else 'private'
            db.execute('INSERT OR IGNORE INTO record_meta_12 VALUES(?,?,?,?)',(kind,ident,property,vis))

def property_from_title(title):
    return 'home' if title.startswith('Main residence: ') else 'rental' if title.startswith('Rental property: ') else 'shared'

def private(scope):return scope=='terminal' or scope.startswith('web:')

def visible_facts(db,scope,columns='id,key,value,updated'):
    # columns is a developer constant, not user input.
    suffix='' if private(scope) else " WHERE id IN (SELECT item FROM record_meta_12 WHERE kind='fact' AND visibility='shared')"
    return db.execute('SELECT '+columns+' FROM facts_10'+suffix+' ORDER BY key').fetchall()

def put(db,kind,ident,title,scope):
    visibility='private' if kind=='fact' and private(scope) else 'shared'
    db.execute('INSERT INTO record_meta_12 VALUES(?,?,?,?) ON CONFLICT(kind,item) DO UPDATE SET property=excluded.property,visibility=excluded.visibility',(kind,ident,property_from_title(title),visibility))
