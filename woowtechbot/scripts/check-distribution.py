#!/usr/bin/env python3
"""Small, offline distribution preflight. Never changes remote or HA state.

Exit 0: local checks passed; exit 1: local check failure; exit 2: input error.
This checks this repository's simple scalar/flow-list manifest style, not the
complete Supervisor YAML schema. Live distribution acceptance is always separate.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re


ROOT = Path(__file__).resolve().parents[1]
VERSION = r"\d+\.\d+\.\d+(?:-rc\.\d+|-dev\.207)?"
IMAGE = r"ghcr\.io/[a-z0-9][a-z0-9_.-]*/(?:[a-z0-9_.-]|\{arch\})+"
# Home Assistant architecture names, in the order the manifest and the lock list them.
# amd64 is the full image; aarch64 is the Lite image (no document/data tool layer).
ARCHES = ["amd64", "aarch64"]


def read(root, name):
    """Refuse links rather than following a fixture outside the selected tree."""
    path = root / name
    if not path.is_relative_to(root) or any(
        p.is_symlink() for p in (path, *path.parents) if p.is_relative_to(root)
    ):
        raise ValueError("linked input")
    return path.read_bytes()


def scalar(text, key):
    values = re.findall(r"^" + re.escape(key) + r":\s*(.*?)\s*$", text, re.M)
    if len(values) != 1:
        raise ValueError("missing or duplicate scalar")
    value = values[0]
    if value.startswith('"'):
        value = json.loads(value)
    elif value.startswith("'") and value.endswith("'"):
        value = value[1:-1].replace("''", "'")
    if not isinstance(value, str) or not value:
        raise ValueError("unsupported scalar")
    return value


def release_reference(config, lock):
    version = scalar(config, "version")
    image = scalar(config, "image")
    arch = scalar(config, "arch")
    if not re.fullmatch(VERSION, version) or version != lock.get("version"):
        raise ValueError("release version mismatch")
    if arch != "[" + ", ".join(ARCHES) + "]" or lock.get("arch") != ARCHES:
        raise ValueError("unverified architecture or unsupported manifest style")
    if not re.fullmatch(IMAGE, image):
        raise ValueError("image must be an untagged GHCR name using only {arch}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]*", scalar(config, "slug")):
        raise ValueError("invalid slug")
    return [image.replace("{arch}", name) + ":" + version for name in ARCHES]


def manifest_entries(text):
    entries = {}
    for line in text.splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  ([A-Za-z0-9_./+@=-]+)", line)
        if not match:
            raise ValueError("invalid checksum entry")
        digest, name = match.groups()
        path = PurePosixPath(name)
        if (path.is_absolute() or ".." in path.parts or path.as_posix() != name
                or name == "SHA256SUMS" or name in entries):
            raise ValueError("unsafe or duplicate checksum path")
        entries[name] = digest
    if not entries:
        raise ValueError("empty checksum manifest")
    return entries


def audit(root):
    checks = []
    def add(check, status, **facts):
        checks.append({"check": check, "status": status, **facts})

    config = read(root, "config.yaml").decode()
    lock = json.loads(read(root, "source.lock.json"))
    references = release_reference(config, lock)
    repository = read(root, "repository.yaml").decode()
    expected_repo = "https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on"
    add("ha.root_repository_metadata", "pass" if (
        scalar(repository, "url") == expected_repo
        and scalar(repository, "name") and scalar(repository, "maintainer")
    ) else "blocked")
    add("ha.root_config_discoverable", "pass", basis="Supervisor **/config.* rule; static only")
    add("release.config_lock_reference", "pass", expected_images=references)

    license_ok = b"Apache License" in read(root, "LICENSE") and bool(read(root, "NOTICE").strip())
    add("oss.license_notice_present", "pass" if license_ok else "blocked")
    prepare = read(root, "scripts/prepare-source.py").decode()
    build = read(root, "scripts/build.sh").decode()
    dockerfile = read(root, "Dockerfile").decode()
    aarch64_dockerfile = read(root, "Dockerfile.aarch64").decode()
    lite_dockerfile = read(root, "Dockerfile.aarch64-lite").decode()
    exclusion_ok = (not (root / "enterprise").exists()
                    and 'm.name.split("/")[0] != "enterprise"' in prepare
                    and 'test ! -e "$source_dir/enterprise"' in build
                    and "--target oss-server" in build
                    and "/app/dist-server/enterprise" in build
                    and "COPY LICENSE NOTICE CHANGES.md" in dockerfile
                    and "COPY LICENSE NOTICE CHANGES.md" in aarch64_dockerfile
                    and "COPY LICENSE NOTICE CHANGES.md" in lite_dockerfile)
    add("oss.enterprise_exclusion_controls", "pass" if exclusion_ok else "blocked",
        scope="source/build guards; not an image filesystem inspection")

    fonts = json.loads(read(root, "addon/pairing-ui/fonts/fonts.lock.json"))
    fonts_ok = bool(fonts)
    for font in fonts:
        name = font.get("file", "")
        if not re.fullmatch(r"[a-z0-9-]+\.ttf", name):
            raise ValueError("unsafe font filename")
        fonts_ok &= hashlib.sha256(read(root, "addon/pairing-ui/fonts/" + name)).hexdigest() == font.get("sha256")
    for name in ("noto-sans-tc-OFL.txt", "outfit-OFL.txt", "poppins-OFL.txt"):
        fonts_ok &= bool(read(root, "addon/pairing-ui/fonts/" + name).strip())
    add("vendor.ui_font_hashes_notices", "pass" if fonts_ok else "blocked", count=len(fonts))
    qr = json.loads(read(root, "addon/vendor/qrcode-terminal/package.json"))
    add("vendor.qr_version_notice", "pass" if qr.get("version") == "0.12.0" and
        read(root, "addon/vendor/qrcode-terminal/LICENSE").strip() else "blocked")

    sums = read(root, "toolchain/locks/SHA256SUMS")
    entries = manifest_entries(sums.decode())
    mirrors = ("package.json", "package-lock.json", "requirements-hashed.txt")
    mirrors_ok = all(hashlib.sha256(read(root, "toolchain/locks/" + name)).hexdigest()
                     == entries.get(name) for name in mirrors)
    add("vendor.lock_mirrors", "pass" if mirrors_ok else "blocked", manifest_entries=len(entries))
    arm_entries = manifest_entries(read(root, "toolchain/aarch64/locks/SHA256SUMS").decode())
    arm_mirrors_ok = (
        all(hashlib.sha256(read(root, "toolchain/locks/" + name)).hexdigest() == arm_entries.get(name)
            for name in ("package.json", "package-lock.json"))
        and hashlib.sha256(read(root, "toolchain/aarch64/locks/requirements-hashed.txt")).hexdigest()
        == arm_entries.get("requirements-hashed.txt"))
    amd_sources = json.loads(read(root, "toolchain/locks/sources.json"))
    add("vendor.amd64_sources_cover_manifest", "pass" if set(amd_sources) == set(entries) else "blocked",
        scope="every audited amd64 bundle file has a public source or a repository file; fetch-vendor.py verifies the bytes")
    add("vendor.aarch64_lock_mirrors", "pass" if arm_mirrors_ok else "blocked", manifest_entries=len(arm_entries))
    arm_sources = json.loads(read(root, "toolchain/aarch64/locks/sources.json"))
    add("vendor.aarch64_sources_cover_manifest", "pass" if set(arm_sources) == set(arm_entries) else "blocked")
    add("vendor.aarch64_bundle_delivery", "observation", present=(root / "toolchain/vendor-aarch64").is_dir(),
        scope="assembled by toolchain/scripts/fetch-vendor.py from pinned public sources; absence blocks nothing")
    bundle = root / "toolchain/vendor"
    add("vendor.bundle_delivery", "observation", present=bundle.is_dir(),
        required_path="toolchain/vendor/", required_entries=len(entries),
        scope="source rebuild only; absence does not block prebuilt image installation",
        note="a supplied bundle still requires validate-inputs.sh before rebuilding")
    wheel_input = "toolchain/locks/sandbox-pip-installed.txt"
    add("vendor.wheel_lock_regeneration_input", "observation",
        present=(root / wheel_input).is_file(), required_path=wheel_input,
        scope="lock regeneration only; existing hashed requirements are present")
    add("licenses.material_inventory", "observation",
        scope="not completed here; no conclusion about redistribution rights")

    workflow = read(root, ".github/workflows/check.yml").decode()
    add("ci.source_checks_configured", "pass" if "scripts/check.sh" in workflow else "blocked")
    add("ci.check_workflow_scope", "observation",
        note="source checks only; existing manual build/publish digest evidence remains valid")
    return {
        "kind": "offline_distribution_preflight",
        "local_checks_passed": not any(c["status"] == "blocked" for c in checks),
        "source_build_bundle_present": bundle.is_dir(),
        "prebuilt_image_installation": "not_evaluated_by_offline_checker",
        "checks": checks,
    }


def self_test():
    fixture = json.loads(read(ROOT, "scripts/fixtures/distribution.json"))
    results = []
    base = {"version": '"0.1.7-rc.11"', "image": "ghcr.io/woowtech/{arch}-woowtechbot",
            "arch": "[amd64, aarch64]", "slug": "woowtechbot"}
    for case in fixture["release_cases"]:
        values = {**base, **case.get("overrides", {})}
        config = "\n".join(key + ": " + value for key, value in values.items())
        config += case.get("suffix", "")
        lock = {"version": "0.1.7-rc.11", "arch": ["amd64", "aarch64"], **case.get("lock_overrides", {})}
        try:
            refs = release_reference(config, lock)
            passed = case["valid"] and refs == fixture["expected_images"]
        except (ValueError, TypeError):
            passed = not case["valid"]
        results.append({"id": case["id"], "passed": passed})
    for case in fixture["checksum_cases"]:
        text = "\n".join("f" * 64 + "  " + name for name in case["paths"])
        try:
            manifest_entries(text)
            passed = case["valid"]
        except ValueError:
            passed = not case["valid"]
        results.append({"id": case["id"], "passed": passed})
    return {"kind": "synthetic_fixture_only", "tests": len(results),
            "passed": all(r["passed"] for r in results), "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    try:
        result = self_test() if args.self_test else audit(args.root.resolve())
    except (OSError, ValueError, KeyError, TypeError, AttributeError, UnicodeError):
        # Exceptions can contain file contents. Never echo raw exception text.
        print(json.dumps({"kind": "input_error", "detail": "required input missing, linked, invalid, or unsupported"}))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("passed", result.get("local_checks_passed", False)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
