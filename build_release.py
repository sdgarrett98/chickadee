"""Maintainer tool. Generate a manifest from the fixed public source list."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from manage import FILES, SOURCE, read, sha

spec = dict(build=int(sys.argv[1]), files={name: sha(read(SOURCE / name)) for name in FILES})
raw = (json.dumps(spec, indent=2, sort_keys=True) + '\n').encode()
(SOURCE / 'release.txt').write_bytes(raw)
print(sha(raw))
