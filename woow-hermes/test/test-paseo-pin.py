#!/usr/bin/env python3
"""The Agent Connect rc.6 pin: one line in vendor/paseo/PROVENANCE.json, checked against GitHub.

`"commit"` in vendor/paseo/PROVENANCE.json is the only place this repository names the plugin commit
the add-on recommends and bundles the host files of. Docs point to that file instead of repeating it,
so moving to the tagged release is a one-line change. This check enforces that, and:

  * while tag v0.1.5-rc.6 does not exist, the pin must be the reviewed candidate (plugin PR #24 head)
    and carry "pre_tag_candidate" on the same line (the add-on PR stays a draft; nothing here is a
    release);
  * once the tag exists, the pin must equal the commit the tag points to and "pre_tag_candidate" must
    be gone, so this check turns red on the first run after the tag until that line is replaced;
  * at the pin, the four host files equal the bundled bytes and plugin.yaml's version equals
    PROVENANCE's; the runtime revision (runtime/package.json version + first 12 hex of the
    package-lock.json SHA-256) and the plugin's install space figure (INSTALL_PEAK_MIB) are the
    ones DOCS/README/CHANGELOG tell members.

--offline skips the GitHub lookups (tag and raw files) and keeps the local structure checks.
"""
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import urllib.request

ADDON = pathlib.Path(__file__).resolve().parents[1]
REPO = ADDON.parent
PROVENANCE = ADDON / "vendor/paseo/PROVENANCE.json"
PLUGIN = "WOOWTECH/hermes-paseo-plugin"
TAG = "v0.1.5-rc.6"
# Reviewed rc.6 candidate (plugin PR #24 head); valid only while the tag does not exist.
CANDIDATE = "1afcf35486ee3fa52900e200043f1eb20be6a5cf"
HOST_FILES = ("dashboard_control.py", "profile_lifecycle.py", "resource_limits.py", "hermes")
SELF = "hermes/test/test-paseo-pin.py"
PIN_FILE = "hermes/vendor/paseo/PROVENANCE.json"

failures = []


def check(condition, message):
    if not condition:
        failures.append(message)


def fetch(url):
    with urllib.request.urlopen(url, timeout=30) as response:
        return response.read()


text = PROVENANCE.read_text()
pin = json.loads(text)
target = pin.get("commit", "")
check(re.fullmatch(r"[0-9a-f]{40}", target) is not None, "PROVENANCE.json commit must be a full 40-hex commit")
commit_lines = [line for line in text.splitlines() if '"commit"' in line]
check(len(commit_lines) == 1, 'PROVENANCE.json must have exactly one line with "commit"')
marked = "pre_tag_candidate" in pin
if marked:
    check(len(commit_lines) == 1 and '"pre_tag_candidate"' in commit_lines[0]
          and sum('pre_tag_candidate' in line for line in text.splitlines()) == 1,
          'pre_tag_candidate must sit on the "commit" line, so the tag change is one line')
check(set(pin) - {"pre_tag_candidate"} == {"repository", "commit", "version", "source_directory", "sha256"},
      "PROVENANCE.json keys")
check(pin.get("repository") == f"https://github.com/{PLUGIN}", "PROVENANCE.json repository")
check(pin.get("source_directory") == "host", "PROVENANCE.json source_directory")

# The pin is not repeated anywhere else (not even shortened).
tracked = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z"], capture_output=True, check=True).stdout
for name in tracked.decode().split("\0"):
    path = REPO / name
    if not name or name in (SELF, PIN_FILE) or not path.is_file():
        continue
    body = path.read_bytes().decode(errors="replace")
    if target and target[:10] in body:
        failures.append(f"{name} repeats the Agent Connect pin; point to vendor/paseo/PROVENANCE.json instead")
    if CANDIDATE[:10] in body:
        failures.append(f"{name} names the rc.6 candidate commit")

docs = (ADDON / "DOCS.md").read_text()
readme = (ADDON / "README.md").read_text()
changelog = (ADDON / "CHANGELOG.md").read_text()
version = re.search(r"^version: (\S+)$", (ADDON / "config.yaml").read_text(), re.M).group(1)
top = changelog.split("\n## ", 1)[0]
check(top.startswith(f"## {version}\n"), f"CHANGELOG.md must start with ## {version}")
for name, body in (("DOCS.md", docs), ("README.md", readme), ("CHANGELOG.md", top)):
    check("PROVENANCE.json" in body, f"{name} must point to vendor/paseo/PROVENANCE.json for the commit")
    check(f"`{pin.get('version')}`" in body or f"`v{pin.get('version')}`" in body,
          f"{name} must name plugin {pin.get('version')}")

state = "offline"
if "--offline" not in sys.argv[1:]:
    refs = subprocess.run(["git", "ls-remote", "--tags", f"https://github.com/{PLUGIN}.git",
                           f"refs/tags/{TAG}", f"refs/tags/{TAG}^{{}}"],
                          capture_output=True, text=True, timeout=60, check=True).stdout.split("\n")
    rows = dict(reversed(line.split("\t")) for line in refs if line)
    tagged = rows.get(f"refs/tags/{TAG}^{{}}") or rows.get(f"refs/tags/{TAG}")
    if tagged:
        state = "released"
        check(target == tagged, f"{TAG} is published at {tagged}: set PROVENANCE.json commit to it (one line)")
        check(not marked, f"{TAG} is published: drop pre_tag_candidate from that line")
    else:
        state = "pending"
        check(target == CANDIDATE, f"{TAG} is not published: the only allowed pin is the reviewed candidate")
        check(marked, f"{TAG} is not published: keep pre_tag_candidate on the commit line")
    if target:
        raw = f"https://raw.githubusercontent.com/{PLUGIN}/{target}/"
        for name in HOST_FILES:
            check(fetch(raw + "host/" + name) == (ADDON / "vendor/paseo" / name).read_bytes(),
                  f"host/{name} at the pin differs from the bundled host file")
        plugin_version = re.search(r"^version: (\S+)$", fetch(raw + "plugin.yaml").decode(), re.M)
        check(plugin_version and plugin_version.group(1) == pin.get("version"),
              "plugin.yaml version at the pin differs from PROVENANCE.json version")
        package = json.loads(fetch(raw + "runtime/package.json"))
        lock = hashlib.sha256(fetch(raw + "runtime/package-lock.json")).hexdigest()
        revision = f"{package['version']}-{lock[:12]}"
        layout = fetch(raw + "src/runtime-layout.mjs").decode()
        suffix = re.search(r"PASEO_VERSION\+'-(r\d+)-'\+lockSha256\.slice\(0,12\)", layout)
        check(suffix and package["version"].endswith("-" + suffix.group(1)),
              "runtime/package.json version and src/runtime-layout.mjs revision disagree")
        for name, body in (("DOCS.md", docs), ("README.md", readme), ("CHANGELOG.md", top)):
            check(f"`{revision}`" in body, f"{name} must name runtime {revision}")
        peak = re.search(r"INSTALL_PEAK_MIB = (\d+);", fetch(raw + "src/host-capacity.mjs").decode())
        check(peak is not None, "src/host-capacity.mjs INSTALL_PEAK_MIB not found")
        if peak:
            for name, body in (("DOCS.md", docs), ("CHANGELOG.md", top)):
                check(f"{peak.group(1)} MiB" in body, f"{name} must give the plugin's {peak.group(1)} MiB install space")
        print(f"pin {target[:12]}: runtime {revision}, install space {peak and peak.group(1)} MiB")
else:
    check(not marked or target == CANDIDATE, "pre_tag_candidate only goes with the reviewed candidate")

if failures:
    for failure in failures:
        print("FAIL:", failure)
    sys.exit(1)
print(f"ok: Agent Connect pin {target[:12]} ({state}); host files, version, runtime and space "
      + ("checked against GitHub" if state != "offline" else "not fetched (offline)"))
if state == "pending":
    print(f"::warning::Agent Connect {TAG} is not tagged yet: vendor/paseo/PROVENANCE.json pins the "
          "reviewed candidate; keep this PR a draft. After the tag: replace the commit line (one line).")
