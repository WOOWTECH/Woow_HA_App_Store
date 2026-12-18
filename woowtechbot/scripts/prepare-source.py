#!/usr/bin/env python3
"""Export the pinned OSS revision into a disposable build context: patches, page transformation, branding, Dockerfile."""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]

# Apply in this order. --pin refreshes the patch digests, while the lock
# independently verifies the complete port before HA-specific transformations.
# series:begin
SERIES = (
    ("0006-brand-code.patch", "74b29eb7c0d300b341d8cf780a7b4d9af6540f809e0089eb3b2ca72e1822bdbc"),
    ("0007-about-attribution.patch", "c75655a5a3ea1e632543c79de6e7b985b467a0d04f49a4582039d4e0ed67e4e0"),
    ("0020-zh-tw-translations.patch", "bb3ab298e22db98d4568b17ff77bda1cf5554cc663a1c8bf6064ae3c11dc98e3"),
    ("0021-207-integration.patch", "41c5c846652deca5eb97dea32d87412f0f6c8ac0ab4fce6adfcf95267f0b88bc"),
    ("0032-rich-file-generation-and-previews.patch", "0d3a2579620ef1fdc24dcf8ec748e00cf4b6dc2e9f5f6484bab59a986ffde006"),
    ("0037-workspace-cli-temp.patch", "91a7fb6b388c1162204ca43fb8cd6dece2bd9d6282ac4def8ad59bf03c9317cc"),
    ("0038-message-download-sandbox.patch", "0ca3f8330ea33f0152f567c5364fee33d5b2f5ab020474585fa3b6b7f24dfa8e"),
)
# series:end

NODE_BASE = re.compile(r"(?m)^(FROM(?: --platform=\S+)? )node:24-bookworm-slim(?= AS |\s*$)")
REBRAND_NEEDLE = "COPY . .\n# The Cloud home runs these as root"
# Grok Build's engine is driven by Cursor's SDK, which is proprietary (NOTICE): upstream stages it beside DuckDB, and
# without it the engine reports itself unavailable. It is removed in the build stage, so no layer of the image holds it.
DUCKDB_STAGE = '  && mv "dist-native/duckdb/linux-$arch" dist-native/duckdb/target && chmod -R go-w dist-native/duckdb\n'
DUCKDB_STAGE_WITHOUT_GROK_BUILD = (
    '  && mv "dist-native/duckdb/linux-$arch" dist-native/duckdb/target \\\n'
    "  && rm -rf dist-native/duckdb/target/node_modules/@cursor \\\n"
    "  && chmod -R go-w dist-native/duckdb\n"
)
OSS_STAGE = (
    "\nFROM server AS oss-server\n"
    "COPY LICENSE NOTICE /usr/share/doc/openmausbot/\n"
    "COPY third_party /usr/share/doc/openmausbot/third_party\n"
    "RUN test ! -e /app/dist-server/enterprise && grep -q 'woowtechbot app icon' /app/dist/app-icon.svg"
    " && test -z \"$(find /app /usr/local/lib/node_modules -name '@cursor' -print -quit)\""
    " && claude --version && codex --version\n"
)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    return sha256(path.read_bytes()) if path.is_file() else None


def tree_digest(directory):
    """One digest over the names and contents of every file below `directory`."""
    digest = hashlib.sha256()
    for path in sorted(p for p in directory.rglob("*") if p.is_file()):
        digest.update(path.relative_to(directory).as_posix().encode() + b"\0" + bytes.fromhex(file_digest(path)))
    return digest.hexdigest()


def listing_digest(context):
    """SHA-256 of git ls-tree -rz, reconstructed without an index or Git writes."""
    digest = hashlib.sha256()
    for path in sorted(context.rglob("*"), key=lambda p: os.fsencode(p.relative_to(context))):
        if path.is_symlink():
            raise RuntimeError(f"unexpected link in source: {path}")
        if path.is_dir():
            continue
        data = path.read_bytes()
        mode = b"100755" if path.stat().st_mode & 0o111 else b"100644"
        oid = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest().encode()
        digest.update(mode + b" blob " + oid + b"\t" + os.fsencode(path.relative_to(context)) + b"\0")
    return digest.hexdigest()


def export_source(repo, commit, context):
    """The commit's files without enterprise/, from an archive that holds nothing but files and directories."""
    with tempfile.TemporaryDirectory(prefix="woowtechbot-archive-", dir=context.parent) as scratch:
        archive_path = Path(scratch) / "source.tar"
        with archive_path.open("wb") as archive:
            subprocess.run(["git", "-C", str(repo), "archive", commit, "--", ".", ":(top,exclude)enterprise"], stdout=archive, check=True)
        with tarfile.open(archive_path) as archive:
            members = [m for m in archive.getmembers() if m.name.split("/")[0] != "enterprise"]
            for member in members:
                path = PurePosixPath(member.name)
                if path.is_absolute() or ".." in path.parts or not (member.isfile() or member.isdir()):
                    raise RuntimeError("unexpected archive member")
            archive.extractall(context, members=members, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))


def patch_paths(patch, cwd, env):
    """The paths a patch names, as `git apply --numstat -z` lists them (a rename names both ends)."""
    out = subprocess.run(["git", "apply", "--numstat", "-z", str(patch)], cwd=cwd, env=env, check=True, capture_output=True).stdout
    tokens, paths, at = out.split(b"\0"), [], 0
    while at < len(tokens) and tokens[at]:
        name = tokens[at].split(b"\t", 2)[2]
        if name:
            paths.append(name.decode())
            at += 1
        else:
            paths += [tokens[at + 1].decode(), tokens[at + 2].decode()]
            at += 3
    return paths


def check_series(patches, series):
    """Every patch of the series is there with its digest, and nothing else is in patches/."""
    names = [name for name, _ in series]
    present = sorted(p.name for p in patches.iterdir())
    if present != sorted(names):
        raise RuntimeError(f"patches/ and the series differ: missing {sorted(set(names) - set(present))}, "
                           f"not in the series {sorted(set(present) - set(names))}")
    for name, digest in series:
        actual = sha256((patches / name).read_bytes())
        if digest is None:
            raise RuntimeError(f"{name} has no digest in the series yet (it is {actual}); run prepare-source.py --pin")
        if actual != digest:
            raise RuntimeError(f"{name} is {actual}, the series pins {digest}")


def apply_series(context, patches, series):
    """Applies each patch, and proves it by checking that every file it names is different afterwards."""
    # A disposable export under this repository must not inherit its Git root: git apply otherwise silently skips every
    # path outside the working directory's prefix.
    env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(context.parent)}
    for name, _ in series:
        patch = patches / name
        paths = patch_paths(patch, context, env)
        before = {path: file_digest(context / path) for path in paths}
        subprocess.run(["git", "apply", str(patch)], cwd=context, env=env, check=True)
        left = [path for path in paths if file_digest(context / path) == before[path]]
        if not paths or left:
            raise RuntimeError(f"{name} did not change {left or 'any file'}")


def replace_once(text, needle, replacement, what):
    if text.count(needle) != 1:
        raise RuntimeError(f"upstream Dockerfile changed; review the {what} before building")
    return text.replace(needle, replacement)


def edit_dockerfile(context, lock):
    dockerfile = context / "Dockerfile"
    text, bases = NODE_BASE.subn(lambda match: match[1] + lock["node_base"], dockerfile.read_text())
    if bases != 3:
        raise RuntimeError("expected exactly three Node base declarations")
    text = replace_once(text, REBRAND_NEEDLE, "COPY . .\nRUN sh .woowtechbot/rebrand.sh /src\n# The Cloud home runs these as root", "rebrand step")
    text = replace_once(text, DUCKDB_STAGE, DUCKDB_STAGE_WITHOUT_GROK_BUILD, "DuckDB staging step")
    dockerfile.write_text(text + OSS_STAGE)
    # The licence texts of the bundled third-party software travel in the image (OSS_STAGE), so the build must be sent them.
    ignore = context / ".dockerignore"
    lines = ignore.read_text().splitlines(keepends=True)
    # rebrand.mjs rewrites the translation hashes before the server build.
    kept = [line for line in lines if line.strip() not in {"third_party", "src/locales/source-hashes.json"}]
    if [line.strip() for line in lines].count("third_party") != 1:
        raise RuntimeError("upstream .dockerignore changed; review how third_party reaches the build")
    ignore.write_text("".join(kept))


def stage_branding(context, root):
    """rebrand.sh needs the build stage's node_modules, so it runs inside the image build, as on PaaS."""
    staged = context / ".woowtechbot"
    staged.mkdir()
    shutil.copyfile(root / "branding/rebrand.sh", staged / "rebrand.sh")
    for name in ("rebrand", "assets"):
        shutil.copytree(root / "branding" / name, staged / name)


def transform_frontend(context, root):
    subprocess.run(["node", str(root / "frontend/transform.mjs"), str(context)], check=True)
    subprocess.run(["node", str(root / "frontend/version-brand-assets.mjs"), str(context)], check=True)


def prepare(repo, output, root=ROOT, series=None):
    series = SERIES if series is None else series
    lock = json.loads((root / "source.lock.json").read_text())
    output = output.resolve()
    if output.exists():
        raise RuntimeError("output already exists; choose a new build directory")
    check_series(root / "patches", series)
    subprocess.run(["git", "-C", str(repo), "cat-file", "-e", lock["upstream_commit"] + "^{commit}"], check=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="woowtechbot-source-", dir=output.parent) as temporary:
        context = Path(temporary) / "source"
        context.mkdir()
        export_source(repo, lock["upstream_commit"], context)
        if json.loads((context / "package.json").read_text()).get("version") != lock["upstream_version"]:
            raise RuntimeError("the pinned commit is not the upstream version the lock names")
        notices = {name: file_digest(context / name) for name in ("LICENSE", "NOTICE")}
        if any(notices[name] != file_digest(root / name) for name in notices):
            raise RuntimeError("upstream notice changed; take the new LICENSE and NOTICE into this repository first")
        if not (context / "third_party").is_dir():
            raise RuntimeError("upstream has no third_party folder; the image's licence texts need one")
        third_party = tree_digest(context / "third_party")
        apply_series(context, root / "patches", series)
        if "port_commit" in lock:
            actual = listing_digest(context)
            if actual != lock["port_listing_sha256"]:
                raise RuntimeError(f"patched files differ from port {lock['port_commit']} (listing SHA-256 {actual})")
            print("Verified patched OSS tree against", lock["port_commit"])
        transform_frontend(context, root)
        # What the image carries as licence texts is what upstream ships, whatever the patches and the page transformation did.
        if {name: file_digest(context / name) for name in notices} != notices or tree_digest(context / "third_party") != third_party:
            raise RuntimeError("a patch or a transformation changed LICENSE, NOTICE or third_party")
        if (context / "enterprise").exists():
            raise RuntimeError("enterprise/ must not be part of the build context")
        stage_branding(context, root)
        edit_dockerfile(context, lock)
        context.rename(output)
    print("Prepared OSS source at", output)


def pin_series(root=ROOT, script=None):
    """Writes the digests of the files in patches/ into SERIES."""
    script = script or Path(__file__).resolve()
    text = script.read_text()
    rows = []
    for name, _ in SERIES:
        patch = root / "patches" / name
        if not patch.is_file():
            raise RuntimeError(f"{name} is not in patches/")
        rows.append(f'    ("{name}", "{sha256(patch.read_bytes())}"),\n')
    block = "# series:begin\nSERIES = (\n" + "".join(rows) + ")\n# series:end\n"
    pinned, count = re.subn(r"# series:begin\n.*?# series:end\n", lambda _: block, text, count=1, flags=re.S)
    if count != 1:
        raise RuntimeError("the series markers are missing")
    script.write_text(pinned)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, help="a Git repository that holds the pinned upstream commit")
    parser.add_argument("--output", type=Path, default=ROOT / ".build/upstream")
    parser.add_argument("--pin", action="store_true", help="write the SHA-256 of each patch in patches/ into the series")
    args = parser.parse_args(argv)
    try:
        if args.pin:
            pin_series()
        elif args.repo is None:
            parser.error("--repo is required")
        else:
            subprocess.run([sys.executable, "-B", str(ROOT / "scripts/check-core.py"), "ha"], check=True)
            prepare(args.repo, args.output)
    except (RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit(f"prepare-source: {error}")


if __name__ == "__main__":
    main()
