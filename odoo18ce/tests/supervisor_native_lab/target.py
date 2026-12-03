#!/usr/bin/env python3
"""Disposable local addon: write only a synthetic marker under its /data."""
import json
import os
from pathlib import Path
import secrets
import signal
import time

identity = json.loads(Path('/identity.json').read_text())['nonce']
marker = Path('/data/synthetic-marker')
try:
    fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
except FileExistsError:
    if marker.is_symlink() or marker.read_text() != identity:
        raise SystemExit('synthetic marker mismatch')
else:
    with os.fdopen(fd, 'w') as stream:
        stream.write(identity)
        stream.flush()
        os.fsync(stream.fileno())
print('SYNTHETIC_START %s %s' % (identity, secrets.token_hex(16)), flush=True)
signal.signal(signal.SIGTERM, lambda *_: exit(0))
while True:
    time.sleep(60)
