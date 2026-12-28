#!/usr/bin/env python3
"""0.1.23: ddgs and what it needs at run time are pinned, and the image keeps no uv cache.

Up to 0.1.22 the Dockerfile pinned only `ddgs==9.16.0`; its HTTP client primp was resolved at build
time, so the published 0.1.21 has primp 2.0.2 and a CI rebuild of the same source got 2.0.3. Since
0.1.22 web search really uses ddgs. This test checks, without Docker:
  * the Dockerfile installs exactly deps/ddgs.txt, hash-checked, without resolving dependencies and
    without a uv cache, runs deps/check-deps.py right after, and the build proofs refuse the cache;
  * the pin files have the right form (hashes on what is installed, none on what the base gives);
  * check-deps.py itself: it passes on a made-up site that matches and fails on every kind of drift
    (a different primp, a missing or doubled package, a new unpinned requirement, a cache left);
  * the candidate job runs the image check.
The candidate job (test/test-deps-image.py) runs check-deps.py inside the built image."""
import pathlib
import re
import subprocess
import sys
import tempfile

ADDON = pathlib.Path(__file__).resolve().parent.parent
DEPS = ADDON / "deps"
CHECK = DEPS / "check-deps.py"
DOCKERFILE = (ADDON / "Dockerfile").read_text()
WORKFLOW = (ADDON.parent / ".github/workflows/publish-hermes-addon-images.yml").read_text()

# 1. Dockerfile: one ddgs install, from the pin file, hashed, no resolution, no cache, then checked.
flat = DOCKERFILE.replace("\\\n", " ")
installs = [line for line in flat.splitlines() if re.search(r"\bpip install\b", line)]
assert len(installs) == 1, installs
install = installs[0]
for flag in ("--no-cache", "--no-deps", "--require-hashes", "-r /tmp/woow-deps/ddgs.txt", '--target="$SITE"'):
    assert flag in install, (flag, install)
assert "ddgs==" not in DOCKERFILE and "DDGS_VERSION" not in DOCKERFILE, "pin ddgs in deps/ddgs.txt only"
assert re.search(r"^COPY deps/ /tmp/woow-deps/$", DOCKERFILE, re.M)
after = install.split("-r /tmp/woow-deps/ddgs.txt", 1)[1]
assert "/tmp/woow-deps/check-deps.py --forbid /root/.cache/uv" in after, after
assert after.rstrip().endswith("rm -rf /tmp/woow-deps"), after
assert "rm -rf /root/.cache/uv" not in DOCKERFILE, "--no-cache must leave no cache; the check proves it"
proofs = flat.split("# Build-time proofs.", 1)[1].split("ARG BUILD_VERSION", 1)[0]
assert "test ! -e /root/.cache/uv;" in proofs, "the last build proof must refuse a uv cache"

# 2. Pin files.
HASHED = re.compile(r"^[a-z0-9-]+==[0-9][0-9a-z.]* --hash=sha256:[0-9a-f]{64}$")
PLAIN = re.compile(r"^[a-z0-9-]+==[0-9][0-9a-z.]*$")


def pins(path):
    return [line for line in path.read_text().splitlines() if line.strip() and not line.startswith("#")]


installed, base = pins(DEPS / "ddgs.txt"), pins(DEPS / "ddgs-base.txt")
assert installed and all(HASHED.match(line) for line in installed), installed
assert base and all(PLAIN.match(line) for line in base), base
names = {line.split("==")[0] for line in installed}
assert {"ddgs", "primp"} <= names, names
assert not names & {line.split("==")[0] for line in base}

# 3. check-deps.py on made-up sites.
GOOD = {
    "ddgs": ("9.16.0", ["click>=8.1.8", "primp>=1.3.1", "lxml>=4.9.4", 'pytest>=8.4.1; extra == "dev"',
                        'fastapi>=0.135.1; extra == "api"']),
    "primp": ("2.0.2", ["certifi ; extra == 'dev'",
                        "typing-extensions ; python_full_version < '3.12' and extra == 'dev'"]),
    "click": ("8.5.0", []),
    "lxml": ("6.1.3", ['cssselect>=0.7; extra == "cssselect"']),
}
PINS = {"ddgs.txt": installed, "ddgs-base.txt": base}


def site(root, packages, extra=()):
    root.mkdir(parents=True)
    for name, (version, requires) in list(packages.items()) + list(extra):
        info = root / f"{name}-{version}.dist-info"
        info.mkdir()
        body = ["Metadata-Version: 2.4", f"Name: {name}", f"Version: {version}"]
        body += [f"Requires-Dist: {r}" for r in requires]
        (info / "METADATA").write_text("\n".join(body) + "\n")
    return root


def run(root, *args, deps=DEPS):
    return subprocess.run([sys.executable, "-I", str(CHECK), "--path", str(root), "--deps", str(deps), *args],
                          capture_output=True, text=True, timeout=60)


with tempfile.TemporaryDirectory() as tmp:
    tmp = pathlib.Path(tmp)
    good = site(tmp / "good", GOOD)
    r = run(good, "--forbid", str(tmp / "no-cache"))
    assert r.returncode == 0 and r.stdout.startswith("ok: ") and "primp 2.0.2" in r.stdout, r

    cases = {
        "primp 2.0.3": ({**GOOD, "primp": ("2.0.3", [])}, (), "primp is 2.0.3, pinned 2.0.2"),
        "lxml from a newer base": ({**GOOD, "lxml": ("6.2.0", [])}, (), "lxml is 6.2.0, pinned 6.1.3"),
        "click missing": ({k: v for k, v in GOOD.items() if k != "click"}, (), "click is not installed"),
        "new requirement": ({**GOOD, "ddgs": ("9.16.0", GOOD["ddgs"][1] + ["httpx>=0.28"])}, (),
                            "ddgs 9.16.0 needs httpx, which deps/ does not pin"),
        "primp twice": (GOOD, (("primp", ("2.0.3", [])),), "primp is installed 2 times"),
    }
    for label, (packages, extra, message) in cases.items():
        r = run(site(tmp / label.replace(" ", "-"), packages, extra))
        assert r.returncode == 1 and f"FAIL: {message}" in r.stdout, (label, r)

    cache = tmp / "cache" / "uv"
    cache.mkdir(parents=True)
    r = run(good, "--forbid", str(cache))
    assert r.returncode == 1 and f"FAIL: {cache} exists" in r.stdout, r

    bad = tmp / "bad-deps"
    bad.mkdir()
    (bad / "ddgs.txt").write_text("ddgs==9.16.0\n")  # no hash
    (bad / "ddgs-base.txt").write_text("\n".join(base) + "\n")
    r = run(good, deps=bad)
    assert r.returncode != 0 and "expected name==version --hash=sha256" in r.stdout + r.stderr, r

# 4. The candidate job checks the built image.
assert "python3 hermes/test/test-deps-image.py ha-hermes-candidate:smoke" in WORKFLOW
assert "python3 test/test-deps-pin.py" in WORKFLOW

print(f"deps pin: ok ({', '.join(installed_line.split(' ')[0] for installed_line in installed)} hashed; "
      f"{', '.join(base)} from the base; check-deps catches {len(cases) + 2} kinds of drift)")
