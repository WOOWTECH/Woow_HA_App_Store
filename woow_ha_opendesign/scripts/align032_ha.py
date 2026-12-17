#!/usr/bin/env python3
"""Verify the public Agent Connect release, then optionally update the HA pin."""
import argparse
from hashlib import sha1, sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sys
import tarfile
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
REPO = "WOOWTECH/opendesign-paseo-plugin"
URL = f"https://github.com/{REPO}"
API = f"https://api.github.com/repos/{REPO}"
PACKAGE = "@woowtech/opendesign-cli-image"
VERSION = "0.3.2"
COMMIT = "b49e27deb69b7c953c5867a4de91dd7f49310a93"
ARCHIVE_SHA256 = "a98326718b0be7515bd5042bd3d083a5cfa58e0d2c3ba91737740975ced260fa"
LOCK_SHA256 = "96b43cb752f82c973211c13bf5548b3bef0381f6463711ea55cd34601574385b"
# Git tree of 57a29c8ee0ccfa0629f02c226e4d11cf1574f8af. A squash may
# change the commit. The tag must resolve to this exact reviewed tree.
TREE = "ae29601023f42e952de92a74b24ade652eebcb49"
RUNTIME_LOCK = "vendor/pi-paseo/runtime/package-lock.json"
LIMIT = 8 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_sums(data, assets):
    sums = {}
    for line in data.decode("ascii").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64}) [ *](\S+)", line)
        require(match and match[2] not in sums, "Invalid or duplicate SHA256SUMS entry")
        sums[match[2]] = match[1]
    for name, content in assets.items():
        require(sums.get(name) == sha256(content).hexdigest(), f"SHA256SUMS mismatch for {name}")


def unpack(archive):
    files = {}
    size = 0
    with tarfile.open(fileobj=BytesIO(archive), mode="r:gz") as tar:
        for item in tar:
            name = item.name.removeprefix("package/")
            size += item.size
            require(item.isfile() and item.name == "package/" + name and size <= LIMIT
                    and not {"", ".", "..", "node_modules"}.intersection(name.split("/"))
                    and name not in files and name != "package-lock.json", "Invalid npm pack member")
            files[name] = tar.extractfile(item).read()
    return files


def check_package(files):
    pkg = json.loads(files["package.json"])
    launcher = json.loads(files["launcher/open-design.json"])
    outer = json.loads(files["package-lock.json"])
    managed = json.loads(files[RUNTIME_LOCK])["packages"]
    require(pkg["name"] == outer["name"] == PACKAGE and
            pkg["version"] == launcher["version"] == outer["version"] ==
            outer["packages"][""]["version"] == VERSION, "Package or lock version mismatch")
    require(pkg["dependencies"] == outer["packages"][""]["dependencies"], "Dependency mismatch")
    require(launcher["name"] == "woow-paseo" and launcher["title"] == "Agent Connect" and
            launcher["od"]["launch"]["path"] == "/paseo/setup/", "Unexpected launcher")
    for entries in (outer["packages"], managed):
        versions = {v["version"] for k, v in entries.items() if k.endswith("node_modules/cross-spawn")}
        require(versions == {"7.1.2"},
                "Missing or unexpected cross-spawn pin")
    for name in ("cli", "server"):
        require(managed[f"node_modules/@getpaseo/{name}"]["version"] == "0.17.5", "Paseo mismatch")
    for name in ("host/ha-ingress.mjs", "host/adapter.mjs", "host/standalone.mjs",
                 "bin/serve.mjs", "launcher/SKILL.md", "scripts/prepare-managed-runtime.mjs",
                 "scripts/smoke-managed-runtime.mjs", "ui/setup.js", "ui/setup.css"):
        require(files.get(name), f"Missing {name}")
    for control in ("login-claude", "login-codex", "login-copy", "login-reauth"):
        require(f'id="{control}"'.encode() in files["ui/setup.html"], "Missing quick sign-in UI")
    return "0.17.5-r2-" + sha256(files[RUNTIME_LOCK]).hexdigest()[:12]


def get(url):
    # Anonymous public URLs only. Never print redirect URLs or server bodies.
    with urlopen(url, timeout=30) as response:
        data = response.read(LIMIT + 1)
    require(len(data) <= LIMIT, "Release input too large")
    return data


def check_release(release):
    require(release.get("draft") is False and release.get("prerelease") is False
            and release.get("published_at") and release.get("tag_name") == "v" + VERSION,
            "Expected a published stable release for the requested tag")


def check_tree(tree, files):
    for name, data in files.items():
        blob_id = sha1(b"blob %d\0" % len(data) + data).hexdigest()
        require(tree.get(name) == blob_id, "Package member or lock differs from Git source")
    # npm pack includes the declared files and directories plus root metadata.
    patterns = json.loads(files["package.json"])["files"]
    expected = {name for name in tree if any(name == p or name.startswith(p + "/") for p in patterns)}
    require(expected <= files.keys(), "Archive omits files declared by package.json")


def fetch_release():
    tag = "v" + VERSION
    release = json.loads(get(f"{API}/releases/tags/{tag}"))
    check_release(release)
    target = json.loads(get(f"{API}/commits/{tag}"))
    commit = target["sha"]
    require(commit == COMMIT and target["commit"]["tree"]["sha"] == TREE,
            "Release tag differs from the reviewed source tree")
    source = json.loads(get(f"{API}/git/trees/{TREE}?recursive=1"))
    require(source["sha"] == TREE and source["truncated"] is False, "Incomplete source tree")
    tree = {f["path"]: f["sha"] for f in source["tree"] if f["mode"] in ("100644", "100755")}

    def download(name):
        assets = [a for a in release["assets"] if a["name"] == name]
        require(len(assets) == 1 and assets[0]["state"] == "uploaded", f"Missing or duplicate {name}")
        data = get(f"{URL}/releases/download/{tag}/{name}")
        require(assets[0]["digest"] == "sha256:" + sha256(data).hexdigest(), f"GitHub digest mismatch for {name}")
        return data

    filename = f"woowtech-opendesign-cli-image-{VERSION}.tgz"
    assets = {name: download(name) for name in (filename, "package-lock.json", "runtime-provenance.json")}
    verify_sums(download("SHA256SUMS"), assets)
    archive, lock = assets[filename], assets["package-lock.json"]
    require(sha256(archive).hexdigest() == ARCHIVE_SHA256 and sha256(lock).hexdigest() == LOCK_SHA256,
            "Release differs from approved inputs")
    proof = json.loads(assets["runtime-provenance.json"])
    require(proof["repository"] == URL and proof["version"] == VERSION and proof["package"] == PACKAGE
            and proof["source_tree"] == TREE and proof["release_target_commit"] == commit
            and proof["package_commit"] == commit and proof["package_and_release_trees_equal"] is True
            and proof["archive"]["sha256"] == ARCHIVE_SHA256 and proof["lock"]["sha256"] == LOCK_SHA256,
            "Conflicting release provenance")
    files = unpack(archive)
    files["package-lock.json"] = lock
    check_tree(tree, files)
    revision = check_package(files)
    return commit, revision, archive, lock


def plan(root, commit, revision, archive, lock):
    vendor = root / "paseo-runtime"
    metadata = vendor / "VENDOR.json"
    tests = root / "tests/paseo-package.test.mjs"
    changes = root / "CHANGELOG.md"
    current = json.loads(metadata.read_bytes())
    old = current["version"]
    require(old in ("0.3.1", VERSION) and current["repository"] == URL and current["package"] == PACKAGE
            and current["paseo_cli_version"] == "0.17.5", "Unexpected local pin")
    incoming = {"package.tgz": archive, "package-lock.json": lock}
    for name, field in (("package.tgz", "archive_sha256"), ("package-lock.json", "lock_sha256")):
        require(sha256((vendor / name).read_bytes()).hexdigest() == current[field], "Modified local runtime")
        if old == VERSION:
            require(sha256(incoming[name]).hexdigest() == current[field], "Published asset has changed")
    require(old != VERSION or current["commit"] == commit, "Published tag has moved")
    verify_sums((vendor / "checksums.sha256").read_bytes(),
                {name: (vendor / name).read_bytes() for name in incoming})
    current.update(version=VERSION, commit=commit, runtime_revision=revision,
                   archive_sha256=sha256(archive).hexdigest(), lock_sha256=sha256(lock).hexdigest(),
                   status=f"public-release-v{VERSION}-verified")
    suite = tests.read_text()
    assertion = f"assert.equal(manifest.version,'{old}')"
    require(suite.count(assertion) == 1, "Unexpected test pin")
    history = changes.read_text()
    heading = "## 0.2.23\n\n"
    note = ("- Agent Connect 0.3.2 adds Claude Code and Codex quick sign-in. Both locks use "
            f"cross-spawn 7.1.2. The bundled Paseo revision is `{revision}`.\n")
    require(history.startswith("# Changelog\n\n" + heading), "Review the HA release version")
    if note not in history:
        history = history.replace(heading, heading + note, 1)
    result = {
        vendor / "package.tgz": archive, vendor / "package-lock.json": lock,
        vendor / "checksums.sha256": "".join(f"{sha256(data).hexdigest()}  {name}\n"
                                            for name, data in incoming.items()).encode(),
        metadata: (json.dumps(current, indent=2) + "\n").encode(),
        tests: suite.replace(assertion, f"assert.equal(manifest.version,'{VERSION}')").encode(),
        changes: history.encode(),
    }
    require(all(p.resolve() == p for p in result), "Refusing redirected destination")
    return {p: data for p, data in result.items() if p.read_bytes() != data}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write verified files locally (default is dry run)")
    args = parser.parse_args()
    release = fetch_release()
    updates = plan(ROOT, *release)
    print(f"Verified v{VERSION}, commit {release[0]}, runtime {release[1]}")
    if args.apply:
        before = {p: p.read_bytes() for p in updates}
        try:
            for path, content in updates.items():
                path.write_bytes(content)
        except OSError:
            for path, content in before.items():
                path.write_bytes(content)
            raise
    print("Updated" if args.apply else "Would update", len(updates), "files")
    for path in updates:
        print(path.relative_to(ROOT))


if __name__ == "__main__":
    try:
        main()
    except HTTPError as error:
        sys.exit(f"Public release unavailable (HTTP {error.code}). No local update.")
    except ValueError as error:
        sys.exit(str(error) if type(error) is ValueError else "Invalid release encoding or metadata")
    except (OSError, KeyError, TypeError, tarfile.TarError) as error:
        sys.exit(f"Alignment failed ({type(error).__name__}). Check the release and local files.")
