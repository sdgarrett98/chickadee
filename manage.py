"""Install and update read-only release files separately from user data."""
import argparse
import contextlib
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from zoneinfo import ZoneInfo

SOURCE = Path(__file__).resolve().parent
HOME = Path.home()
BASE = HOME / '.local/share/chickadee'
DATA = BASE / 'data'
BIN = HOME / '.local/bin/chickadee'
KIT = None
CORE = 'conversation12 conversation17 dialogue163 execution12 inference13 intent13 intent164 interpretation records12 reliability'.split()
MODULES = CORE + 'agent channels chickadee_benchmark164 compare17 household live_email15 local property16 upgrade'.split()
FILES = ['demo.py'] + ['src/' + name + '.py' for name in MODULES]
LIMIT = 180000


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= LIMIT,
            'Expected a regular release file.')
    return path.read_bytes()


def atomic(path, data, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def directory(path):
    require(not path.is_symlink() and not any((p / '.git').exists() for p in (path.resolve(), *path.resolve().parents)),
            'Use a private directory outside Git.')
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.stat()
    require(info.st_uid == os.getuid() and not info.st_mode & 0o077, 'Directory must be owner-only.')


def lock(path):
    file = os.fdopen(os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), 'r+')
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        file.close()
        raise SystemExit('Another session is active. Stop it gracefully before continuing.')
    return file


def fetch(name):
    require(name in FILES + ['release.txt'], 'Unknown download')
    client = http.client.HTTPSConnection('raw.githubusercontent.com', timeout=25)
    try:
        client.request('GET', '/sdgarrett98/chickadee/main/' + name)
        response = client.getresponse()
        require(response.status == 200, 'Release unavailable. Retry later.')
        result = response.read(LIMIT + 1)
        require(len(result) <= LIMIT, 'Release file too large.')
        return result
    finally:
        client.close()


def parse(raw):
    spec = json.loads(raw)
    require(spec.keys() == {'build', 'files'} and type(spec['build']) is int and 0 < spec['build'] < 10**9
            and sorted(spec['files']) == sorted(FILES)
            and all(re.fullmatch('[0-9a-f]{64}', h) for h in spec['files'].values()),
            'Incompatible release. Use a reviewed installer.')
    return spec


def verify(folder, identity):
    require(not folder.is_symlink() and not (folder/'src').is_symlink()
            and {p.name for p in (folder/'src').iterdir()} == {m+'.py' for m in MODULES},
            'Unexpected release directory contents.')
    raw = read(folder / 'release.txt')
    require(sha(raw) == identity, 'Release identity changed.')
    spec = parse(raw)
    for name, digest in spec['files'].items():
        require(sha(read(folder / name)) == digest, 'Release content changed.')
    return spec


def check(db):
    require(db.execute('PRAGMA quick_check').fetchall() == [('ok',)], 'Database check failed.')


def snapshot(src, dst):
    with contextlib.closing(sqlite3.connect(src.as_uri() + '?mode=ro', uri=True)) as source, \
            contextlib.closing(sqlite3.connect(dst)) as target:
        check(source)
        source.backup(target)
        check(target)


def migrate(folder, data):
    code = """import sys, pathlib, sqlite3
sys.chickadee_store=pathlib.Path(sys.argv[1])
sys.path.insert(0,sys.argv[2])
import agent
db=agent.connect()
if db.execute('PRAGMA quick_check').fetchall()!=[('ok',)]: raise RuntimeError()
db.close()
"""
    run(['-c', code, str(data), str(folder / 'src')], folder)


def run(args, cwd):
    p = subprocess.run([sys.executable, '-I', '-B', *args], cwd=cwd, timeout=300,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    require(p.returncode == 0, 'Offline tests or startup validation failed.')


def current():
    path = BASE / 'active'
    require(not path.is_symlink(), 'Invalid release pointer.')
    if not path.exists():
        return None
    name = read(path).decode()
    require(re.fullmatch('[0-9a-f]{64}', name), 'Invalid active release.')
    folder = BASE / name
    verify(folder, name)
    if KIT:
        KIT.verify(folder)
    return folder


def restore():
    marker = BASE / 'pending'
    info = json.loads(read(marker))
    require(re.fullmatch('backup-[0-9]+', info['backup']), 'Check backup metadata.')
    backup = BASE / info['backup']
    if info['existed']:
        snapshot(backup / 'state.db', DATA / 'state.db')
    else:
        for suffix in ('', '-wal', '-shm', '-journal'):
            (DATA / ('state.db' + suffix)).unlink(missing_ok=True)
    if info['old']:
        atomic(BASE / 'active', info['old'].encode())
    else:
        (BASE / 'active').unlink(missing_ok=True)
    marker.unlink()


def activate(folder, old):
    db = DATA / 'state.db'
    config = DATA / 'config.json'
    backup = BASE / ('backup-' + str(time.time_ns()))
    backup.mkdir(mode=0o700)
    atomic(backup / 'config.json', config.read_bytes())
    if db.exists():
        snapshot(db, backup / 'state.db')
    with tempfile.TemporaryDirectory(dir=BASE) as tmp:
        work = Path(tmp)
        if db.exists():
            snapshot(backup / 'state.db', work / 'state.db')
        atomic(work / 'config.json', config.read_bytes())
        migrate(folder, work)
        require(config.read_bytes() == (backup / 'config.json').read_bytes(), 'Settings changed during update.')
        info = dict(backup=backup.name, existed=db.exists(), old=old.name if old else None)
        marker = BASE / 'pending'
        atomic(marker, json.dumps(info).encode())
        try:
            snapshot(work / 'state.db', db)
            migrate(folder, DATA)
            atomic(BASE / 'active', (folder.parent.name if KIT else folder.name).encode())
            marker.unlink()
        except BaseException:
            if marker.exists():
                restore()
            raise


def deploy(raw, source, old, approval=None):
    spec = parse(raw)
    identity = sha(raw)
    if old:
        if identity == old.name:
            print('Already current.')
            return False
        require(spec['build'] > verify(old, old.name)['build'], 'Refusing a downgrade or a changed build.')
        if approval is None and sys.stdin.isatty():
            approval = input('Paste the independently verified release SHA-256, or Enter to cancel: ').strip()
        require(approval == identity, 'No matching approval. No release installed.')
    final = BASE / identity
    with tempfile.TemporaryDirectory(dir=BASE) as temp:
        stage = Path(temp) / 'release'
        (stage / 'src').mkdir(parents=True)
        atomic(stage / 'release.txt', raw)
        for name, digest in spec['files'].items():
            data = source(name)
            require(sha(data) == digest, 'Release mismatch. Try again after publication finishes.')
            atomic(stage / name, data)
        verify(stage, identity)
        print('Running offline regression checks…', flush=True)
        run(['demo.py'], stage)
        if KIT:
            KIT.prepare(stage)
        if final.exists():
            verify(final, identity)
            if KIT:
                KIT.verify(final)
        else:
            stage.rename(final)
        activate(final / 'mac' if KIT else final, old)
    print('Installed build', spec['build'])
    return True


def install_launcher():
    manager = BASE / ('manager.pyz' if KIT else 'manage.py')
    launcher = ('#!/bin/sh\nexec ' + shlex.quote(sys.executable) + ' -I -B ' +
                shlex.quote(str(manager)) + ' "$@"\n').encode()
    BIN.parent.mkdir(parents=True, exist_ok=True)
    require(not BIN.is_symlink() and (not BIN.exists() or read(BIN) == launcher),
            'A different chickadee command already exists. It was left intact.')
    content = Path(sys.argv[0]).read_bytes() if KIT else Path(__file__).read_bytes()
    require(not manager.is_symlink() and (not manager.exists() or manager.read_bytes() == content),
            'Existing manager differs. Use the installed update command.')
    atomic(manager, content)
    atomic(BIN, launcher, 0o700)


def start(folder):
    sys.chickadee_store = DATA
    sys.path.insert(0, str((folder / 'mac' if KIT else folder) / 'src'))
    import agent
    if KIT:
        KIT.start(agent)
    else:
        import local
        local.run(agent)


def main(kit=None):
    global KIT, BASE, DATA
    KIT = kit
    if kit:
        BASE = HOME / '.local/share/chickadee-mac'
        DATA = kit.data()
    os.umask(0o077)
    require(sys.version_info >= (3, 10), 'Use Python 3.10 or newer.')
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['setup','chat','update','doctor','check'], nargs='?', default='chat')
    parser.add_argument('--timezone')
    parser.add_argument('--ollama', action='store_true')
    parser.add_argument('--approve')
    parser.add_argument('--no-start', action='store_true')
    args = parser.parse_args()
    directory(BASE)
    if not kit:
        directory(DATA)
    else:
        kit.preflight()
    sys.dont_write_bytecode = True
    with lock(BASE / 'manager.lock'), lock(DATA / 'agent.lock'):
        for name in ('config.json','state.db','state.db-wal','state.db-shm','state.db-journal'):
            p = DATA / name
            require(not p.is_symlink() and (not p.exists() or
                    (p.is_file() and p.stat().st_uid == os.getuid() and p.stat().st_nlink == 1)),
                    'Unsafe data path. Stopped.')
        if (BASE / 'pending').exists():
            restore()
            raise SystemExit('Recovered interrupted migration. Run doctor before restarting.')
        old = current()
        if args.action == 'setup':
            require(not old or (DATA/'config.json').is_file() and (DATA/'state.db').is_file(),
                    'Existing installation is missing data.')
            if not old and not kit:
                tz = args.timezone or input('Time zone, e.g. Europe/Paris or America/Chicago [UTC]: ').strip() or 'UTC'
                ZoneInfo(tz)
                cfg = DATA / 'config.json'
                if not cfg.exists():
                    require(not (DATA / 'state.db').exists(), 'Unexpected database without settings.')
                    atomic(cfg, json.dumps(dict(timezone=tz, model='granite4:3b', ollama=args.ollama,
                          calendar='Local', reminders='Tasks', gmail={'enabled':False,'mode':'live_search'},
                          imessage_enabled=False)).encode())
            if kit:
                kit.ready()
            install_launcher()
            if not old:
                source = kit.source if kit else lambda name: read(SOURCE / name)
                deploy(source('release.txt'), source, None)
            print('Ready. Run ~/.local/bin/chickadee or ~/.local/bin/chickadee doctor')
            return
        require(old, 'Run setup first.')
        require((DATA / 'state.db').is_file() and (DATA / 'config.json').is_file(), 'Missing local data. Stopped.')
        if args.action == 'doctor':
            with contextlib.closing(sqlite3.connect((DATA / 'state.db').as_uri()+'?mode=ro', uri=True)) as db:
                check(db)
            ZoneInfo(json.loads(read(DATA / 'config.json'))['timezone'])
            run(['demo.py'], old)
            if KIT:
                KIT.doctor(old)
            print('PASS • release files, SQLite, time zone and offline tests • build', parse(read(old/'release.txt'))['build'])
            return
        if args.action in ('update','check'):
            raw = fetch('release.txt')
            if args.action == 'check':
                print('Current build', parse(read(old/'release.txt'))['build'], 'Available', parse(raw)['build'])
                return
            if kit:
                kit.ready()
            changed = deploy(raw, fetch, old, args.approve)
            if args.no_start or not changed:
                return
        start(current())


def cli(kit=None):
    try:
        main(kit)
    except KeyboardInterrupt:
        raise SystemExit('Stopped.')
    except Exception as error:
        raise SystemExit('Stopped safely where possible. Check setup, permissions and connectivity. Error type: ' +
                         type(error).__name__) from None


if __name__ == '__main__':
    cli()
