#!/usr/bin/env bash
set -euo pipefail
python3 tools/infoview/extractor.py --root . --out states.json --no-build --timeout 150
python3 - <<'PY'
from pathlib import Path
import base64, json, gzip, hashlib, textwrap
raw = Path('states.json').read_bytes()
data = json.loads(raw)
assert len(data)==43
assert not any(m['severity']==1 for d in data.values() for m in d['messages'])
assert sum(len(d['goals']) for d in data.values())>500
# Mirror this public artifact in the build log for clients without binary download support.
print('MIL-SHA256',hashlib.sha256(raw).hexdigest())
for i,block in enumerate(textwrap.wrap(base64.b64encode(gzip.compress(raw,mtime=0)).decode(),3500)):
    print('MIL-JSON',i,block)
PY
