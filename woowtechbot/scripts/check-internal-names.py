#!/usr/bin/env python3
"""Offline check that the tree carries no internal host names, home paths or machine names.

This repository is meant to be public. The check scans every tracked (and not ignored)
text file for three kinds of private operating detail:

  internal-host  the operator's own company domain and any host under it, except the hosts the product
                 itself declares (read from addon/odoo-mcp-settings.cjs, never repeated here)
  home-path      a path in somebody's home directory (a /home or /Users path followed by an account
                 name) unless the account is a well-known tool account (see BENIGN_HOME_NAMES)
  machine-name   a machine nickname made of cluster, ws or pi followed by a number

Use reserved example names instead (example.com, example.test, *.invalid) and take real origins
from the environment (see docs/validation/README.md). The few known leftovers in product files are
listed in ALLOWED with the reason; an entry that no longer matches anything is itself an error, so
the list cannot go stale. Findings are printed as path:line:rule without the matched text.

It reads neither binary files nor symbolic links, and it does not look for credentials.

The detector's own self-test runs first on every invocation; --self-test runs only that.

Exit 0: clean; exit 1: findings; exit 2: input error.
"""
import argparse
import fnmatch
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# The product module that declares the only company hosts the add-on itself talks to.
PRODUCT_HOSTS_MODULE = 'addon/odoo-mcp-settings.cjs'

HOST = re.compile(r'(?<![A-Za-z0-9-])(?:[A-Za-z0-9-]+\.)*woowtech\.io(?![A-Za-z0-9-])', re.I)
HOME_PATH = re.compile(r'(?<![A-Za-z0-9_.-])/(?:home|Users)/([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)')
MACHINE = re.compile(r'(?<![A-Za-z0-9_])(?:cluster|ws|pi)[0-9]{1,3}(?![A-Za-z0-9_])', re.I)
RULES = ('internal-host', 'home-path', 'machine-name')

# Account names that appear in third-party or generated text we carry and that say nothing private.
BENIGN_HOME_NAMES = {
    'cua': 'account name inside the upstream computer-use tool text carried by product patches',
    'conda': 'account name inside the build paths recorded in the pinned toolchain lock files',
}

# (path pattern, rule, reason): known leftovers in product files that must stay byte-identical
# because they are pinned by digest or shared with the other editions. Clean them up together with
# the other editions and their digests, then delete the entry here.
ALLOWED = [
    ('branding/assets/src/render-icons.sh', 'machine-name',
     'comment in a product branding script pinned byte for byte to the PaaS image'),
]

# Without a git checkout, skip what .gitignore keeps out anyway (build output and local environments).
SKIP_DIRS = {'.git', 'node_modules', '__pycache__', '.build', '.browser-venv'}


def listed_files(root):
    """Tracked plus untracked-but-not-ignored files; a plain walk when there is no git checkout."""
    if (root / '.git').exists():
        try:
            out = subprocess.run(['git', '-C', str(root), 'ls-files', '-z', '--cached', '--others',
                                  '--exclude-standard'], capture_output=True, check=True).stdout
            return sorted({p for p in out.decode('utf-8', 'surrogateescape').split('\0') if p})
        except (OSError, subprocess.CalledProcessError):
            pass
    found = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in names:
            found.append(os.path.relpath(os.path.join(base, name), root))
    return sorted(found)


def read_text(path):
    try:
        if path.is_symlink() or not path.is_file():
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b'\0' in data[:8192]:
        return None
    return data.decode('utf-8', 'replace')


def declared_hosts(root):
    """Hosts the product module itself names; they are product constants, not leaks."""
    text = read_text(root / PRODUCT_HOSTS_MODULE)
    return {m.group(0).lower() for m in HOST.finditer(text)} if text else set()


def scan(root, allowed=(), benign=None, hosts=None):
    """Return (findings, used_allow_entries, files_scanned). A finding is (path, line, rule)."""
    benign = BENIGN_HOME_NAMES if benign is None else benign
    hosts = declared_hosts(root) if hosts is None else hosts
    findings, used, scanned = [], set(), 0
    for rel in listed_files(root):
        text = read_text(root / rel)
        if text is None:
            continue
        scanned += 1
        for number, line in enumerate(text.splitlines(), 1):
            hits = []
            if any(m.group(0).lower() not in hosts for m in HOST.finditer(line)):
                hits.append('internal-host')
            if any(m.group(1).lower() not in benign for m in HOME_PATH.finditer(line)):
                hits.append('home-path')
            if MACHINE.search(line):
                hits.append('machine-name')
            for rule in hits:
                entry = next((i for i, (pattern, r, _) in enumerate(allowed)
                              if r == rule and fnmatch.fnmatchcase(rel, pattern)), None)
                if entry is None:
                    findings.append((rel, number, rule))
                else:
                    used.add(entry)
    return findings, used, scanned


def run(root):
    allowed = ALLOWED
    findings, used, scanned = scan(root, allowed)
    problems = []
    for path, number, rule in findings:
        problems.append(f'{path}:{number}: {rule} (matched text not shown)')
    for index, (pattern, rule, reason) in enumerate(allowed):
        if not reason.strip() or rule not in RULES:
            problems.append(f'allow-list entry {index} needs a known rule and a reason')
        elif index not in used:
            problems.append(f'stale allow-list entry: {pattern} [{rule}] no longer matches; remove it')
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print(f'internal-names check FAILED: {len(problems)} problem(s) in {scanned} files', file=sys.stderr)
        return 1
    print(f'internal-names check passed: {scanned} files, {len(used)} allow-listed leftover(s)')
    return 0


def self_test():
    """Prove the detector fires and stays quiet, using samples assembled at run time so this file
    does not itself contain what it looks for."""
    dot = '.'
    company = 'woow' + 'tech' + dot + 'io'
    positives = {
        'internal-host': [f'see https://some-bot{dot}{company}/x', f'mail @{company}.', f'any *{dot}{company} host'],
        'home-path': ['/home/' + 'someone' + '/work/x', 'HOME=/Users/' + 'someone'],
        'machine-name': ['ran on ' + 'clus' + 'ter7 today', 'test-' + 'ws' + '97-sparse'],
    }
    negatives = [
        'https://bot.example.com/x and ha.example.test and x.invalid',
        '/home/cua/x and /home/conda. and /home/conda/feedstock_root and /var/lib/home/ and ./home/x/',
        'clusters, pipeline, ws://localhost:1, wss://x.example.com, pi 3.14, version 1.2.10',
        'https://github.com/org/repo and ghcr.io/org/image and a different domain: notwoow' + 'tech' + dot + 'io',
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'product.cjs').write_text(f"host: 'declared{dot}{company}'\n")
        for rule, samples in positives.items():
            (root / f'{rule}.txt').write_text('first line\n' + '\n'.join(samples) + '\n')
        (root / 'quiet.txt').write_text('\n'.join(negatives) + '\n')
        (root / 'binary.bin').write_bytes(b'\0\1\2' + positives['home-path'][0].encode())
        findings, _, scanned = scan(root, hosts={f'declared{dot}{company}'}, benign=BENIGN_HOME_NAMES)
        assert scanned == len(positives) + 2, scanned            # the binary file is skipped
        assert sorted(findings) == sorted((f'{rule}.txt', line, rule) for rule, samples in positives.items()
                                          for line in range(2, 2 + len(samples))), findings
        # the declared product host is allowed everywhere; other hosts are not
        (root / 'declared.txt').write_text(f'declared{dot}{company}\n')
        assert not [f for f in scan(root, hosts={f'declared{dot}{company}'})[0] if f[0] == 'declared.txt']
        assert [f for f in scan(root, hosts=set())[0] if f[0] == 'declared.txt']
        # an allow-list entry silences exactly its rule and file, and is reported used
        entry = [('home-path.txt', 'home-path', 'test')]
        findings, used, _ = scan(root, entry, hosts=set())
        assert ('home-path.txt', 2, 'home-path') not in findings and used == {0}
        assert ('internal-host.txt', 2, 'internal-host') in findings
        # an entry that matches nothing stays unused (run() turns that into an error)
        assert scan(root, [('no-such-file', 'home-path', 'test')], hosts=set())[1] == set()
    assert all(reason.strip() and rule in RULES for _, rule, reason in ALLOWED)
    assert all(reason.strip() for reason in BENIGN_HOME_NAMES.values())
    print('internal-names self-test passed')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--root', type=Path, default=ROOT, help='tree to scan (default: this repository)')
    parser.add_argument('--self-test', action='store_true', help='check the detector itself and exit')
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if not args.root.is_dir():
        print('input error: --root is not a directory', file=sys.stderr)
        return 2
    self_test()            # a detector that cannot fire must not report a clean tree
    return run(args.root.resolve())


if __name__ == '__main__':
    raise SystemExit(main())
