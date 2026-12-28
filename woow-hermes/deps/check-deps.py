#!/usr/bin/env python3
"""Fail when the Python packages ddgs needs at run time differ from deps/*.txt (0.1.23).

Run by the Dockerfile right after the install (so a drifting build fails), by the candidate job on
the built image, and by test/test-deps-pin.py on made-up package folders.

Checks, on the interpreter's import path (or --path DIR, repeatable):
  * every package in ddgs.txt (installed by the add-on, hashed) and ddgs-base.txt (from the base
    image, checked only) is there exactly once, at exactly the pinned version;
  * the requirements of each of them, as evaluated for this interpreter (extras off), are all in
    those two files, so a ddgs or primp bump that brings a new package cannot slip in unpinned;
  * no --forbid path exists (the uv download cache, /root/.cache/uv in the image).
"""
import argparse
import pathlib
import re
import sys
from importlib import metadata

HERE = pathlib.Path(__file__).resolve().parent
PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9.+!_-]+)(\s+--hash=sha256:[0-9a-f]{64})?$")


def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def read_pins(path, hashed):
    pins = {}
    for number, raw in enumerate(path.read_text().splitlines(), 1):
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        match = PIN.match(line)
        if not match or bool(match.group(3)) != hashed:
            form = "name==version --hash=sha256:<64 hex>" if hashed else "name==version (no hash)"
            raise SystemExit(f"FAIL: {path.name}:{number}: expected {form}: {raw}")
        name = norm(match.group(1))
        if name in pins:
            raise SystemExit(f"FAIL: {path.name}:{number}: {name} pinned twice")
        pins[name] = match.group(2)
    return pins


def needed(requirement):
    """Name a Requires-Dist line needs here, or None when its marker is false (extras are off)."""
    head, _, marker = requirement.partition(";")
    name = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", head).group(1)
    marker = marker.strip()
    if not marker:
        return norm(name)
    # `extra == "x"` alone, or and-ed with other clauses, is false with no extras: no packaging needed.
    if "(" not in marker and " or " not in marker and any(
            re.fullmatch(r"""extra\s*==\s*["'][^"']+["']""", clause.strip()) for clause in marker.split(" and ")):
        return None
    try:
        from packaging.markers import Marker
    except ImportError:
        raise SystemExit(f"FAIL: cannot evaluate marker without packaging: {requirement}")
    return norm(name) if Marker(marker).evaluate({"extra": ""}) else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--path", action="append", help="look only here (default: sys.path)")
    parser.add_argument("--forbid", action="append", default=[], help="path that must not exist")
    parser.add_argument("--deps", default=str(HERE), help="folder with ddgs.txt and ddgs-base.txt")
    args = parser.parse_args()
    deps = pathlib.Path(args.deps)
    installed = read_pins(deps / "ddgs.txt", hashed=True)
    base = read_pins(deps / "ddgs-base.txt", hashed=False)
    failures = []
    if "ddgs" not in installed:
        failures.append("ddgs.txt does not pin ddgs")
    for name in sorted(set(installed) & set(base)):
        failures.append(f"{name} is in both ddgs.txt and ddgs-base.txt")
    expected = {**base, **installed}

    found = {}
    for dist in metadata.distributions(path=args.path or sys.path):
        name = dist.metadata["Name"]
        if name:
            found.setdefault(norm(name), []).append(dist)
    for name, version in sorted(expected.items()):
        dists = found.get(name, [])
        versions = sorted({d.version for d in dists})
        if not dists:
            failures.append(f"{name} is not installed (pinned {version})")
        elif len(dists) > 1:
            failures.append(f"{name} is installed {len(dists)} times ({', '.join(versions)})")
        elif versions != [version]:
            failures.append(f"{name} is {versions[0]}, pinned {version}")
        for dist in dists:
            for requirement in dist.requires or []:
                need = needed(requirement)
                if need and need not in expected:
                    failures.append(f"{name} {dist.version} needs {need}, which deps/ does not pin")
    for path in args.forbid:
        if pathlib.Path(path).exists() or pathlib.Path(path).is_symlink():
            failures.append(f"{path} exists")

    if failures:
        for failure in failures:
            print("FAIL:", failure)
        return 1
    pins = ", ".join(f"{name} {version}" for name, version in sorted(expected.items()))
    gone = "; ".join(f"no {path}" for path in args.forbid)
    print(f"ok: {pins}; requirements closed" + (f"; {gone}" if gone else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
