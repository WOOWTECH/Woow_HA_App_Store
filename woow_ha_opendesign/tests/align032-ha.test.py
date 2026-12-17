"""Offline checks with the real archive and lock already pinned by HA."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import align032_ha as align

vendor = ROOT / "paseo-runtime"
manifest = json.loads((vendor / "VENDOR.json").read_bytes())
archive = (vendor / "package.tgz").read_bytes()
lock = (vendor / "package-lock.json").read_bytes()
checksums = (vendor / "checksums.sha256").read_bytes()


class Alignment(unittest.TestCase):
    def test_archive_and_both_locks(self):
        align.verify_sums(checksums, {"package.tgz": archive, "package-lock.json": lock})
        files = align.unpack(archive)
        files["package-lock.json"] = lock
        self.assertEqual(manifest["version"], align.VERSION)
        self.assertEqual(manifest["commit"], align.COMMIT)
        self.assertEqual(manifest["status"], "public-release-v0.3.2-verified")
        self.assertEqual(sha256(archive).hexdigest(), align.ARCHIVE_SHA256)
        self.assertEqual(sha256(lock).hexdigest(), align.LOCK_SHA256)
        revision = align.check_package(files)
        self.assertEqual(revision, manifest["runtime_revision"])
        self.assertEqual(revision, "0.17.5-r2-17794edecfc3")
        for key in ("package-lock.json", align.RUNTIME_LOCK):
            source = json.loads(files[key])
            del source["packages"]["node_modules/cross-spawn"]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "cross-spawn"):
                align.check_package({**files, key: json.dumps(source).encode()})

    def test_reapplying_the_release_needs_no_changes(self):
        updates = align.plan(ROOT, align.COMMIT, manifest["runtime_revision"], archive, lock)
        self.assertEqual(list(updates), [])

    def test_only_published_stable_tag_and_reviewed_tree_are_eligible(self):
        for flags in ({"draft": True}, {"prerelease": True}, {"published_at": None}):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                align.check_release(flags)
        with self.assertRaises(ValueError):
            align.check_release({"tag_name": "v0.3.1"})
        with self.assertRaises(ValueError):
            align.check_tree({}, {"package-lock.json": lock})

    def test_missing_duplicate_or_mismatched_checksum(self):
        for sums, data in [(b"", lock), (checksums * 2, lock), (checksums, lock + b" ")]:
            with self.assertRaises(ValueError):
                align.verify_sums(sums, {"package-lock.json": data})


if __name__ == "__main__":
    unittest.main()
