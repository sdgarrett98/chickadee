"""Run synthetic Chickadee conversations outside the checkout."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='allow local Granite via Ollama')
    parser.add_argument('--try', dest='interactive', action='store_true', help='interactive simulation')
    args = parser.parse_args()
    print('Local Ollama enabled' if args.live else 'Offline. Three language tests use scripted answers.', flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = Path(__file__).resolve().with_name('src')
        if src.is_symlink():
            raise ValueError("Expected a local source directory")
        for name in """agent.py channels.py chickadee_benchmark164.py compare17.py conversation12.py conversation17.py dialogue163.py execution12.py household.py inference13.py intent13.py intent164.py interpretation.py live_email15.py property16.py records12.py reliability.py upgrade.py""".split():
            source = src / name
            if source.is_symlink() or not source.is_file():
                raise ValueError("Expected a regular demo module")
            shutil.copyfile(source, root / source.name)
        (root / '.demo').touch()
        subprocess.run([sys.executable, '-I', 'compare17.py', *sys.argv[1:]], cwd=root, check=True)
        if args.interactive:
            return 0
        rows = json.loads((root / 'results.json').read_text())
        for row in rows:
            print('PASS' if row['passed'] else 'FAIL', row['name'],
                  len(row['calls']), 'inference attempts', row.get('failure', ''))
        core = [r for r in rows if not r['name'].startswith('semantic_')]
        print('Core inference attempts:', sum(len(r['calls']) for r in core))
        return int(len(rows) != 11 or len(core) != 8 or not all(r['passed'] for r in rows)
                   or any(r['calls'] for r in core))

if __name__ == '__main__':
    sys.exit(main())
