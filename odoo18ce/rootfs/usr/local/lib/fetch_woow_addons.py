#!/usr/bin/env python3
"""Fetch the WoowTech modules pinned in woow-addons.lock.json.

    fetch_woow_addons.py <lock file> <destination directory>
    fetch_woow_addons.py --install-list <lock file>

Every source is one git commit, so what arrives is what was pinned. The
destination appears complete or not at all: modules are collected beside it and
renamed into place. A destination that already exists is kept as it is.
The same file serves Woow_ha_odoo (image build) and Woow_podman_odoo (install).
"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

NAME = re.compile(r"[a-z][a-z0-9_]*")
COMMIT = re.compile(r"[0-9a-f]{40}")
REPO = re.compile(r"https://github\.com/WOOWTECH/[A-Za-z0-9_.-]+\.git")
IGNORED = shutil.ignore_patterns(".git*", ".claude", "__pycache__")


def load(path):
    lock = json.loads(Path(path).read_text(encoding="utf-8"))
    known = {"mail"}
    for source in lock["sources"]:
        if not REPO.fullmatch(source["repo"]) or not COMMIT.fullmatch(source["commit"]):
            raise ValueError(f"unsafe source: {source['repo']}")
        for name, module in source["modules"].items():
            if not NAME.fullmatch(name) or name in known:
                raise ValueError(f"unsafe or repeated module: {name}")
            if module["path"] != "." and not NAME.fullmatch(module["path"]):
                raise ValueError(f"unsafe path for {name}")
            known.add(name)
    if set(lock["install"]) != known or len(lock["install"]) != len(known):
        raise ValueError("the install list and the pinned modules differ")
    return lock


def git(directory, *args):
    subprocess.run(["git", "-C", str(directory), *args], check=True, timeout=300,
                   stdout=subprocess.DEVNULL, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})


def collect(source, checkout, target):
    checkout.mkdir()
    git(checkout, "init", "-q")
    git(checkout, "fetch", "-q", "--depth", "1", source["repo"], source["commit"])
    git(checkout, "checkout", "-q", "--detach", source["commit"])
    for name, module in source["modules"].items():
        origin = checkout / module["path"]
        manifest = ast.literal_eval((origin / "__manifest__.py").read_text(encoding="utf-8"))
        if manifest["version"] != module["version"]:
            raise ValueError(f"{name} is {manifest['version']}, the lock says {module['version']}")
        if any(path.is_symlink() for path in origin.rglob("*") if ".git" not in path.parts):
            raise ValueError(f"{name} contains a symbolic link")
        shutil.copytree(origin, target / name, ignore=IGNORED)


def main(argv):
    if len(argv) == 2 and argv[0] == "--install-list":
        print(",".join(load(argv[1])["install"]))
        return 0
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    lock, destination = load(argv[0]), Path(argv[1])
    if destination.is_dir():
        return 0
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".woow-addons-", dir=destination.parent) as work:
        ready = Path(work) / "ready"
        ready.mkdir()
        for index, source in enumerate(lock["sources"]):
            collect(source, Path(work) / str(index), ready)
        for path in [ready, *ready.rglob("*")]:
            path.chmod(0o755 if path.is_dir() else 0o644)
        ready.rename(destination)
    print(f"{len(lock['install']) - 1} WoowTech modules ready in {destination}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except (OSError, ValueError, KeyError, SyntaxError, subprocess.SubprocessError) as error:
        print(f"fetch_woow_addons: {error}", file=sys.stderr)
        raise SystemExit(1)
