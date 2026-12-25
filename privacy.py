"""Inspect the Git index, including forced additions. Never print matching content."""
from pathlib import Path
import re
import subprocess
import sys

def git(*args):
    return subprocess.check_output(['git', *args])

def main():
    rules = git('show', ':.gitignore').decode().splitlines()
    allowed = {line[2:] for line in rules if line.startswith('!/')}
    patterns = [
        r'-----BEGIN [A-Z ]*PRIVATE KEY-----',
        r'\b(?:gh[pousr]_|github_pat_|sk-|xox[baprs]-|AKIA|ASIA|AIza|eyJ)[a-zA-Z0-9_.-]{14,}',
        r'\b\d{6,12}:[\w-]{26,}',
        r'(?i)\b(?:password|api[_-]?key|secret|access[_-]?token|refresh[_-]?token|authorization)["\x27]?\s*[:=]\s*["\x27][^"\x27\n]{8,}["\x27]',
        r'(?i)[a-z0-9._%+-]+@(?!example\.invalid\b)[a-z0-9.-]+\.[a-z]{2,}',
        r'(?i)(?:/[u]sers/|/[h]ome/|[a-z]:\\users\\)[^/\s\\]+',
        r'(?<!\d)(?:\+?1[ .-]?)?\(?[2-9]\d\d\)?[ .-]\d{3}[ .-]\d{4}\b',
        r'(?i)https?://[^/\s]+:[^/\s]+@',
    ]
    failed = False
    for entry in git('ls-files', '--stage', '-z').split(b'\0'):
        if not entry:
            continue
        info, name = entry.split(b'\t', 1)
        mode, sha, stage = info.split()
        path = name.decode()
        if (path not in allowed or mode not in (b'100644', b'100755') or stage != b'0'
                or Path(path).suffix.lower() in ('.db','.sqlite','.json','.log','.pem','.zip','.env')):
            print('Unapproved path or entry type in index')
            failed = True
            continue
        data = git('cat-file', 'blob', sha)
        if len(data) > 150000 or b'\0' in data:
            print('Unexpected binary or large file')
            failed = True
            continue
        for number, line in enumerate(data.decode().splitlines(), 1):
            if any(re.search(pattern, line) for pattern in patterns):
                print(f'Review {path} line {number}')
                failed = True
    if not failed:
        print('Staged privacy checks passed')
    return int(failed)

if __name__ == '__main__':
    sys.exit(main())
