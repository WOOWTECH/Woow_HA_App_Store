#!/usr/bin/env python3
"""Apply the upstream hermes-agent 1.0.1 Dashboard security fix to Hermes v0.23.6.

upstream-1.0.1-dashboard.diff (next to this file) is the upstream change, unchanged,
re-based on v0.23.6 (only line offsets differ). Applied in the add-on build, not to
a running store. Fail-closed: the diff file, every input file and every output file
must have the reviewed SHA-256; nothing is written unless every file transforms to
its pin. A second run on patched files changes nothing. `--check` exits 1 unless
every file already has its patched SHA-256.
"""
import argparse
import hashlib
import re
import stat
from pathlib import Path

DIFF_SHA256 = "fa554d01ef7449762ea27e24de8e548298bce7adcc51eb9d3218a3e55383370f"

# relative path under /opt/hermes: (v0.23.6 SHA-256, patched SHA-256)
FILES = {
    "hermes_cli/dashboard_auth/middleware.py": (
        "63af4eab435750d03450f0c9bbf3db82fa57aa3fe5e703f60be2fe5fe43093d6",
        "19f45c75300a0044fef0883ab4b099d34b10ac5866c2be448aa762b1a4e56cec",
    ),
    "hermes_cli/web_git.py": (
        "0f06118abbaf7bc3d4ce574e67ef0312bd8099c41a850aecdc0f21974ee44a8f",
        "4e72cac346d56a4fe2189cc863f2ec5d38cc827b1514fab6003017fd774282f4",
    ),
}

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def load_diff(data):
    """Return {path: [(old_start, old_len, new_len, lines)]} for the pinned diff only."""
    if sha256(data) != DIFF_SHA256:
        raise ValueError("diff file differs from the reviewed pin")
    files = {}
    hunks = None
    for line in data.decode("utf-8").split("\n")[:-1]:
        if line.startswith("diff --git ") or line.startswith("index ") or line.startswith("--- a/"):
            continue
        if line.startswith("+++ b/"):
            hunks = files.setdefault(line[len("+++ b/"):], [])
            continue
        match = HUNK.match(line)
        if match:
            old_start, old_len, _new_start, new_len = match.groups()
            hunks.append((int(old_start), int(old_len or 1), int(new_len or 1), []))
            continue
        if not line or line[0] not in " +-":
            raise ValueError("unexpected line in diff")
        hunks[-1][3].append(line)
    if sorted(files) != sorted(FILES):
        raise ValueError("diff touches other files than the pinned ones")
    return files


def apply_hunks(source, hunks):
    lines = source.split("\n")
    out = []
    position = 0
    for old_start, old_len, new_len, body in hunks:
        start = old_start - 1
        if start < position:
            raise ValueError("overlapping hunks")
        out.extend(lines[position:start])
        old = [line[1:] for line in body if line[0] in " -"]
        new = [line[1:] for line in body if line[0] in " +"]
        if len(old) != old_len or len(new) != new_len or lines[start:start + old_len] != old:
            raise ValueError("hunk does not match the source")
        out.extend(new)
        position = start + old_len
    out.extend(lines[position:])
    return "\n".join(out)


def regular_file(path):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f"{path.name}: expected a regular file")
    return path.read_bytes()


def patch_directory(directory, check=False):
    hunks = load_diff((Path(__file__).resolve().parent / "upstream-1.0.1-dashboard.diff").read_bytes())
    results = {}
    for rel, (before, after) in FILES.items():
        path = directory / rel
        data = regular_file(path)
        digest = sha256(data)
        if digest == after:
            continue
        if check:
            raise ValueError(f"{rel}: upstream 1.0.1 Dashboard fix missing")
        if digest != before:
            raise ValueError(f"{rel}: source differs from the reviewed v0.23.6 pin")
        result = apply_hunks(data.decode("utf-8"), hunks[rel]).encode("utf-8")
        if sha256(result) != after:
            raise ValueError(f"{rel}: patched output differs from the reviewed pin")
        compile(result, rel, "exec")
        results[path] = result
    for path, result in results.items():
        mode = stat.S_IMODE(path.stat().st_mode)
        path.write_bytes(result)
        path.chmod(mode)
        cache = path.parent / "__pycache__"
        for stale in cache.glob(path.stem + ".*.pyc") if cache.is_dir() else ():
            stale.unlink()
    return sorted(FILES)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("/opt/hermes"))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    names = patch_directory(args.directory, args.check)
    for rel in names:
        print(f"upstream 1.0.1 Dashboard fix: {rel} {FILES[rel][1]} " + ("verified" if args.check else "patched/verified"))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        raise SystemExit(f"[FAIL] {type(error).__name__}: {error}")
