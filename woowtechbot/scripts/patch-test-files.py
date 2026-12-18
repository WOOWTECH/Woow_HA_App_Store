#!/usr/bin/env python3
"""Picks the test files that .github/workflows/patch-tests.yml runs on the prepared source.

Every test file a patch adds or changes runs, so a new patch needs no entry here. Listed below are the exceptions: what
the workflow cannot run, and the upstream tests that always run: those of code the patches change without touching the
test, and of the modules the page transformation edits.
"""
import argparse
import importlib.util
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST = re.compile(r"\.test\.tsx?$")
E2E = re.compile(r"\.e2e\.test\.tsx?$")

# Tests a patch touches that the workflow leaves out, with the reason.
LEFT_OUT = (
    (re.compile(r"\.browser\.test\.tsx?$"), "needs Chrome"),
    (
        re.compile(r"^server/rich-generation\.e2e\.test\.ts$"),
        "needs the renderer tools of the add-on image; verify-image.sh makes every file format with them there",
    ),
)
# Upstream tests of code the patches change without touching the test, and of the modules the page transformation
# (frontend/transform.mjs) edits. The tests of the pair page and of the backup settings are not among them: they assert
# the text of upstream's product name, which the brand patch changes.
ALSO = (
    "server/host/handoff-inbox.test.ts",
    "src/components/AboutDialog.test.ts",
    "src/components/browser/StreamSurface.test.ts",
    "src/components/remote-desktop-panel.focus.test.ts",
    "src/components/remote-desktop-panel.open.test.ts",
    "src/components/remote-desktop-panel.test.ts",
    "src/lib/theme/runtime.dom.test.ts",
    "src/pair/BrowserSignInPage.test.ts",
    "src/rail.theme.test.ts",
)


def load_patch_paths():
    spec = importlib.util.spec_from_file_location("prepare_source", ROOT / "scripts" / "prepare-source.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.patch_paths


def pick(source, patches):
    """The tests to run as (plain, running_server, left_out), each sorted; left_out pairs a path with its reason."""
    source = Path(source).resolve()
    patch_files = sorted(Path(patches).glob("*.patch"))
    if not patch_files:
        raise SystemExit(f"no patches in {patches}")
    patch_paths = load_patch_paths()
    # A source folder inside another repository (the workflow's checkout) must not inherit its root: git apply would list
    # only the paths below the working directory's prefix.
    env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(source.parent)}
    touched = {name for patch in patch_files for name in patch_paths(patch, source, env) if TEST.search(name)}
    missing = [name for name in ALSO if not (source / name).is_file()]
    if missing:
        raise SystemExit(f"upstream no longer has {', '.join(missing)}: update ALSO in {Path(__file__).name}")
    plain, running_server, left_out = [], [], []
    for name in sorted(touched | set(ALSO)):
        if not (source / name).is_file():
            continue  # a test file the patches removed
        reason = next((why for pattern, why in LEFT_OUT if pattern.search(name)), None)
        if reason:
            left_out.append((name, reason))
        else:
            (running_server if E2E.search(name) else plain).append(name)
    return plain, running_server, left_out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, required=True, help="the prepared source")
    parser.add_argument("--patches", type=Path, default=ROOT / "patches")
    parser.add_argument("--write", type=Path, required=True, help="folder for plain.txt and running-server.txt")
    args = parser.parse_args(argv)
    plain, running_server, left_out = pick(args.source.resolve(), args.patches)
    args.write.mkdir(parents=True, exist_ok=True)
    for file, names in (("plain.txt", plain), ("running-server.txt", running_server)):
        (args.write / file).write_text("".join(f"{name}\n" for name in names))
    print(f"{len(plain)} plain test files, {len(running_server)} that start a server")
    for name, reason in left_out:
        print(f"left out: {name} ({reason})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
