"""Exercise installation and rollback in an isolated synthetic home, without network."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manage as m


class Updates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.bin = self.home / '.local/bin/chickadee'
        self.base = self.home / '.local/share/chickadee'
        self.data = self.base / 'data'
        self.env = dict(os.environ, HOME=str(self.home))

    def invoke(self, *args, text=''):
        result = subprocess.run(args, env=self.env, input=text, text=True, capture_output=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_cycle(self):
        cmd = [sys.executable, '-I', str(m.SOURCE/'manage.py'), 'setup', '--timezone', 'UTC']
        self.invoke(*cmd)
        self.assertIn('PASS', self.invoke(self.bin, 'doctor'))
        config = self.data / 'config.json'
        original = config.read_bytes()
        self.assertFalse(json.loads(original)['ollama'])
        self.assertEqual(self.data.stat().st_mode & 0o077, 0)
        self.invoke(self.bin, text='Schedule lunch tomorrow at noon\nRemind me to clean the filter tomorrow\nRemember the filter size at the main residence is 20x25x1\n/exit\n')
        def persists():
            answer = self.invoke(self.bin, text='Show my calendar\nShow my reminders\nShow saved facts\n/exit\n')
            self.assertIn('lunch', answer)
            self.assertIn('filter', answer)
            self.assertIn("20 x 25 x 1", answer)
            self.assertEqual(original, config.read_bytes())
        persists()
        self.invoke(*cmd)
        with patch.multiple(m, BASE=self.base, DATA=self.data):
            old = m.current()
            spec = m.parse(m.read(old / 'release.txt'))
            spec['build'] += 1
            raw = json.dumps(spec).encode()
            source = lambda name: m.read(m.SOURCE / name)
            with m.lock(self.data / 'agent.lock'):
                result = subprocess.run([self.bin,'doctor'], env=self.env, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
            with self.assertRaises(SystemExit):
                m.deploy(raw, source, old, 'wrong')
            with self.assertRaises(SystemExit):
                m.deploy(raw, lambda name:b'corruption', old, m.sha(raw))
            with self.assertRaises(SystemExit):
                m.parse(raw.replace(b'demo.py', b'../leak'))
            real = m.migrate
            def fail(folder, data):
                real(folder, data)
                if data == self.data:
                    db = sqlite3.connect(data/'state.db')
                    db.execute('DELETE FROM local_items')
                    db.commit()
                    db.close()
                    raise RuntimeError('injected failure after migration')
            with patch.object(m, 'migrate', fail), self.assertRaises(RuntimeError):
                m.deploy(raw, source, old, m.sha(raw))
            self.assertEqual(m.current(), old)
            persists()
            self.assertTrue(m.deploy(raw, source, old, m.sha(raw)))
            self.assertFalse(m.deploy(raw, source, m.current()))
            with self.assertRaises(SystemExit):
                m.deploy(m.read(old/'release.txt'),source,m.current(),old.name)
            persists()
            self.assertEqual(m.current().name, m.sha(raw))
            self.assertFalse((self.base/'pending').exists())
            self.assertTrue(any(self.base.glob('backup-*/state.db')))
            self.assertFalse((m.SOURCE/'src/config.json').exists())

    def test_unsafe_paths(self):
        link = self.home / 'link'
        link.symlink_to(self.home)
        with self.assertRaises(SystemExit):
            m.directory(link)
        (self.home / '.git').mkdir()
        with self.assertRaises(SystemExit):
            m.directory(self.base)


if __name__ == '__main__':
    unittest.main()
