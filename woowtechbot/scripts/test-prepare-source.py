#!/usr/bin/env python3
"""prepare-source.py against a small upstream repository: what it builds, and each way it must refuse to build."""
import contextlib
import hashlib
import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().with_name("prepare-source.py")
DIGEST = "sha256:" + "ab" * 32
DOCKERFILE = """FROM node:24-bookworm-slim AS tunnel
FROM --platform=$BUILDPLATFORM node:24-bookworm-slim AS build
COPY . .
# The Cloud home runs these as root
RUN arch=x64 \\
  && OMB_DUCKDB_ARCH=$arch node scripts/prepare-duckdb.mjs \\
  && mv "dist-native/duckdb/linux-$arch" dist-native/duckdb/target && chmod -R go-w dist-native/duckdb
FROM node:24-bookworm-slim AS runtime
FROM runtime AS server
"""


def load():
    spec = importlib.util.spec_from_file_location("prepare_source", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(*command, cwd, **kwargs):
    return subprocess.run(command, cwd=cwd, check=True, capture_output=True, text=True, **kwargs).stdout


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class PrepareSource(unittest.TestCase):
    def setUp(self):
        self.module = load()
        self.module.transform_frontend = lambda context, root: write(context / "src/transformed.txt", "page\n")
        self.scratch = tempfile.TemporaryDirectory(prefix="prepare-source-test-")
        self.addCleanup(self.scratch.cleanup)
        base = Path(self.scratch.name)
        self.repo, self.root, self.build = base / "upstream", base / "repository", base / "build"
        self.files = {
            "package.json": json.dumps({"name": "upstream", "version": "9.9.9"}),
            "LICENSE": "Apache License\n", "NOTICE": "Upstream notice\n", "third_party/a/LICENSE": "MIT\n",
            "Dockerfile": DOCKERFILE, ".dockerignore": "node_modules\nthird_party\nsrc/locales/source-hashes.json\nlogs\n",
            "src/hello.txt": "hello\n", "src/other.txt": "other\n", "enterprise/secret.txt": "closed\n", "enterprise-notes.txt": "kept\n",
        }
        for name, text in self.files.items():
            write(self.repo / name, text)
        run("git", "init", "-q", cwd=self.repo)
        run("git", "add", "-A", cwd=self.repo)
        run("git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-q", "-m", "upstream", cwd=self.repo)
        self.commit = run("git", "rev-parse", "HEAD", cwd=self.repo).strip()
        write(self.root / "LICENSE", self.files["LICENSE"])
        write(self.root / "NOTICE", self.files["NOTICE"])
        write(self.root / "source.lock.json", json.dumps({"upstream_commit": self.commit, "upstream_version": "9.9.9", "node_base": f"node:24-bookworm-slim@{DIGEST}"}))
        write(self.root / "branding/rebrand.sh", "#!/bin/sh\n")
        write(self.root / "branding/rebrand/rebrand.mjs", "// rebrand\n")
        write(self.root / "branding/assets/icon.svg", "<svg/>\n")
        (self.root / "patches").mkdir()

    def patch(self, name, **changes):
        """Writes patches/<name>: `changes` maps a path to its new text, or None to delete it."""
        work = Path(self.scratch.name) / f"work-{name}"
        run("git", "clone", "-q", str(self.repo), str(work), cwd=self.scratch.name)
        for path, text in changes.items():
            if text is None:
                (work / path).unlink()
            else:
                write(work / path, text)
        run("git", "add", "-A", cwd=work)
        diff = run("git", "diff", "--cached", "--binary", cwd=work)
        (self.root / "patches" / name).write_text(diff)
        return name

    def series(self, *names):
        return tuple((name, hashlib.sha256((self.root / "patches" / name).read_bytes()).hexdigest()) for name in names)

    def prepare(self, series=()):
        with contextlib.redirect_stdout(io.StringIO()):
            self.module.prepare(self.repo, self.build, root=self.root, series=series)

    def refused(self, message, series=(), error=RuntimeError):
        with self.assertRaisesRegex(error, message):
            self.prepare(series)
        self.assertFalse(self.build.exists(), "a refused build leaves nothing behind")

    def test_builds_the_context_the_image_is_made_from(self):
        series = self.series(self.patch("0001-first.patch", **{"src/hello.txt": "changed\n"}), self.patch("0002-second.patch", **{"src/other.txt": None, "src/new.txt": "new\n"}))
        self.prepare(series)
        self.assertEqual((self.build / "src/hello.txt").read_text(), "changed\n")
        self.assertFalse((self.build / "src/other.txt").exists())
        self.assertEqual((self.build / "src/new.txt").read_text(), "new\n")
        self.assertEqual((self.build / "src/transformed.txt").read_text(), "page\n")
        self.assertTrue((self.build / ".woowtechbot/rebrand.sh").is_file() and (self.build / ".woowtechbot/rebrand/rebrand.mjs").is_file() and (self.build / ".woowtechbot/assets/icon.svg").is_file())
        self.assertEqual((self.build / "enterprise-notes.txt").read_text(), "kept\n", "only the enterprise folder is left out")
        self.assertFalse((self.build / "enterprise").exists())
        self.assertEqual((self.build / ".dockerignore").read_text(), "node_modules\nlogs\n", "the licence texts of third_party reach the build")
        self.assertEqual([path.name for path in self.build.parent.iterdir() if path != self.build and path.is_dir() and path.name.startswith("woowtechbot-")], [], "no scratch folder is left")

    def test_the_dockerfile_is_edited_where_upstream_has_its_anchors(self):
        self.prepare()
        text = (self.build / "Dockerfile").read_text()
        pinned = f"node:24-bookworm-slim@{DIGEST}"
        self.assertEqual(text.count(pinned), 3)
        self.assertNotRegex(text, r"node:24-bookworm-slim(?!@)")
        self.assertIn("COPY . .\nRUN sh .woowtechbot/rebrand.sh /src\n# The Cloud home runs these as root", text)
        self.assertIn('  && mv "dist-native/duckdb/linux-$arch" dist-native/duckdb/target \\\n  && rm -rf dist-native/duckdb/target/node_modules/@cursor \\\n  && chmod -R go-w dist-native/duckdb\n', text)
        self.assertTrue(text.endswith("&& claude --version && codex --version\n"))
        self.assertIn("\nFROM server AS oss-server\nCOPY LICENSE NOTICE /usr/share/doc/openmausbot/\nCOPY third_party /usr/share/doc/openmausbot/third_party\n", text)
        self.assertIn("test -z \"$(find /app /usr/local/lib/node_modules -name '@cursor' -print -quit)\"", text.split("FROM server AS oss-server")[1])

    def test_patches_apply_inside_another_repository(self):
        # A build folder under a Git checkout must not make `git apply` skip the paths outside its prefix.
        run("git", "init", "-q", cwd=self.scratch.name)
        name = self.patch("0001-first.patch", **{"src/hello.txt": "changed\n"})
        self.prepare(self.series(name))
        self.assertEqual((self.build / "src/hello.txt").read_text(), "changed\n")

    def test_every_patch_is_listed_with_its_digest_and_nothing_else_is_in_the_folder(self):
        name = self.patch("0001-first.patch", **{"src/hello.txt": "changed\n"})
        digests = self.series(name)
        self.refused("not in the series \\['0001-first.patch'\\]")
        write(self.root / "patches/README", "not a patch\n")
        self.refused("not in the series \\['README'\\]", digests)
        (self.root / "patches/README").unlink()
        self.refused("missing \\['0002-gone.patch'\\]", digests + (("0002-gone.patch", "0" * 64),))
        self.refused("pins " + "0" * 64, ((name, "0" * 64),))
        self.refused("has no digest in the series yet \\(it is [0-9a-f]{64}\\); run prepare-source.py --pin", ((name, None),))
        (self.root / "patches" / name).write_text((self.root / "patches" / name).read_text() + "\n")
        self.refused("is [0-9a-f]{64}, the series pins", digests)

    def test_a_patch_that_does_not_apply_stops_the_build(self):
        name = self.patch("0001-first.patch", **{"src/hello.txt": "changed\n"})
        (self.repo / "src/hello.txt").write_text("hello, moved on\n")
        run("git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-q", "-am", "moved on", cwd=self.repo)
        lock = json.loads((self.root / "source.lock.json").read_text())
        lock["upstream_commit"] = run("git", "rev-parse", "HEAD", cwd=self.repo).strip()
        write(self.root / "source.lock.json", json.dumps(lock))
        self.refused(".", self.series(name), error=subprocess.CalledProcessError)

    def test_a_patch_that_changes_nothing_is_not_taken_for_applied(self):
        name = self.patch("0001-first.patch", **{"src/hello.txt": "changed\n"})
        applied = subprocess.run

        def skipped(command, *args, **kwargs):
            """What `git apply` does outside the prefix of its checkout: report success and leave the files alone."""
            if command[:2] == ["git", "apply"] and "--numstat" not in command:
                return subprocess.CompletedProcess(command, 0)
            return applied(command, *args, **kwargs)

        with mock.patch.object(subprocess, "run", skipped):
            self.refused("0001-first.patch did not change \\['src/hello.txt'\\]", self.series(name))
        (self.root / "patches" / name).write_text("")
        self.refused(".", self.series(name), error=(RuntimeError, subprocess.CalledProcessError))

    def test_a_patch_may_rename_a_file(self):
        name = "0001-rename.patch"
        work = Path(self.scratch.name) / "work-rename"
        run("git", "clone", "-q", str(self.repo), str(work), cwd=self.scratch.name)
        run("git", "mv", "src/hello.txt", "src/renamed.txt", cwd=work)
        (self.root / "patches" / name).write_text(run("git", "diff", "--cached", "-M", cwd=work))
        self.prepare(self.series(name))
        self.assertTrue((self.build / "src/renamed.txt").is_file() and not (self.build / "src/hello.txt").exists())

    def test_the_licence_texts_are_upstreams_before_and_after_the_patches(self):
        for name in ("LICENSE", "NOTICE"):
            write(self.root / name, "another text\n")
            self.refused("upstream notice changed")
            write(self.root / name, self.files[name])
        for path, text in (("NOTICE", "edited\n"), ("LICENSE", "edited\n"), ("third_party/a/LICENSE", "edited\n"), ("third_party/b/LICENSE", "added\n")):
            name = self.patch(f"0001-{path.replace('/', '-')}.patch", **{path: text})
            self.refused("changed LICENSE, NOTICE or third_party", self.series(name))
            (self.root / "patches" / name).unlink()

    def test_port_listing_includes_executable_bits_and_contents(self):
        listing = subprocess.check_output(["git", "ls-tree", "-rz", self.commit], cwd=self.repo)
        expected = hashlib.sha256(listing).hexdigest()
        files = Path(self.scratch.name) / "listing"
        for name, text in self.files.items():
            write(files / name, text)
        self.assertEqual(self.module.listing_digest(files), expected)
        (files / "Dockerfile").chmod(0o755)
        self.assertNotEqual(self.module.listing_digest(files), expected)
        (files / "Dockerfile").chmod(0o644)
        write(files / "Dockerfile", "changed")
        self.assertNotEqual(self.module.listing_digest(files), expected)

    def test_the_pinned_revision_must_be_the_version_the_lock_names(self):
        lock = json.loads((self.root / "source.lock.json").read_text())
        write(self.root / "source.lock.json", json.dumps({**lock, "upstream_version": "9.9.8"}))
        self.refused("not the upstream version the lock names")

    def test_an_unknown_commit_stops_the_build(self):
        lock = json.loads((self.root / "source.lock.json").read_text())
        write(self.root / "source.lock.json", json.dumps({**lock, "upstream_commit": "0" * 40}))
        self.refused(".", error=subprocess.CalledProcessError)

    def test_an_existing_output_is_not_overwritten(self):
        self.build.mkdir()
        (self.build / "keep").write_text("mine\n")
        with self.assertRaisesRegex(RuntimeError, "output already exists"):
            self.prepare()
        self.assertEqual((self.build / "keep").read_text(), "mine\n")

    def test_a_link_in_the_archive_is_refused(self):
        (self.repo / "link").symlink_to("/etc/passwd")
        run("git", "add", "-A", cwd=self.repo)
        run("git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-q", "-m", "link", cwd=self.repo)
        lock = json.loads((self.root / "source.lock.json").read_text())
        write(self.root / "source.lock.json", json.dumps({**lock, "upstream_commit": run("git", "rev-parse", "HEAD", cwd=self.repo).strip()}))
        self.refused("unexpected archive member")

    def test_a_changed_dockerfile_stops_the_build(self):
        cases = {
            "exactly three Node base": DOCKERFILE.replace("FROM node:24-bookworm-slim AS runtime", "FROM node:22-bookworm-slim AS runtime"),
            "rebrand step": DOCKERFILE.replace("# The Cloud home runs these as root", "# The Cloud home runs these as a user"),
            "DuckDB staging step": DOCKERFILE.replace("&& mv \"dist-native/duckdb/linux-$arch\" dist-native/duckdb/target && chmod", "&& mv dist-native/duckdb/linux-$arch dist-native/duckdb/target && chmod"),
        }
        for message, text in cases.items():
            with self.subTest(message):
                write(self.repo / "Dockerfile", text)
                run("git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-q", "-am", message, cwd=self.repo)
                lock = json.loads((self.root / "source.lock.json").read_text())
                write(self.root / "source.lock.json", json.dumps({**lock, "upstream_commit": run("git", "rev-parse", "HEAD", cwd=self.repo).strip()}))
                self.refused(message)

    def test_a_dockerignore_without_third_party_stops_the_build(self):
        write(self.repo / ".dockerignore", "node_modules\n")
        run("git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-q", "-am", "ignore", cwd=self.repo)
        lock = json.loads((self.root / "source.lock.json").read_text())
        write(self.root / "source.lock.json", json.dumps({**lock, "upstream_commit": run("git", "rev-parse", "HEAD", cwd=self.repo).strip()}))
        self.refused("upstream .dockerignore changed")

    def test_upstream_without_third_party_stops_the_build(self):
        run("git", "rm", "-rq", "third_party", cwd=self.repo)
        run("git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-q", "-m", "without third_party", cwd=self.repo)
        lock = json.loads((self.root / "source.lock.json").read_text())
        write(self.root / "source.lock.json", json.dumps({**lock, "upstream_commit": run("git", "rev-parse", "HEAD", cwd=self.repo).strip()}))
        self.refused("no third_party folder")

    def test_pin_writes_the_digests_of_the_patches_into_the_series(self):
        copy = Path(self.scratch.name) / "prepare-source.py"
        copy.write_text(SCRIPT.read_text())
        names = [name for name, _ in self.module.SERIES]
        for number, name in enumerate(names):
            write(self.root / "patches" / name, f"patch {number}\n")
        self.module.pin_series(self.root, copy)
        pinned = importlib.util.spec_from_file_location("pinned", copy)
        module = importlib.util.module_from_spec(pinned)
        pinned.loader.exec_module(module)
        self.assertEqual([name for name, _ in module.SERIES], names)
        self.assertEqual([digest for _, digest in module.SERIES], [hashlib.sha256(f"patch {number}\n".encode()).hexdigest() for number in range(len(names))])
        once = copy.read_text()
        self.module.pin_series(self.root, copy)
        self.assertEqual(copy.read_text(), once, "pinning again changes nothing")
        (self.root / "patches" / names[3]).unlink()
        with self.assertRaisesRegex(RuntimeError, f"{names[3]} is not in patches/"):
            self.module.pin_series(self.root, copy)

    def test_the_repository_series_names_each_patch_once_in_number_order(self):
        names = [name for name, _ in self.module.SERIES]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(names, sorted(names))
        for name in names:
            self.assertRegex(name, r"^\d{4}-[a-z0-9-]+\.patch$")


if __name__ == "__main__":
    unittest.main()
