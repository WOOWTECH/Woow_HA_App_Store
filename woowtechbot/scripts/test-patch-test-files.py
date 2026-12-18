#!/usr/bin/env python3
import contextlib
import importlib.util
import io
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("patch_test_files", ROOT / "scripts" / "patch-test-files.py")
picker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(picker)


def new_file(name):
    return f"diff --git a/{name} b/{name}\nnew file mode 100644\n--- /dev/null\n+++ b/{name}\n@@ -0,0 +1 @@\n+x\n"


def changed_file(name):
    return f"diff --git a/{name} b/{name}\n--- a/{name}\n+++ b/{name}\n@@ -1 +1 @@\n-x\n+y\n"


def removed_file(name):
    return f"diff --git a/{name} b/{name}\ndeleted file mode 100644\n--- a/{name}\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n"


def renamed_file(old, new):
    return f"diff --git a/{old} b/{new}\nsimilarity index 100%\nrename from {old}\nrename to {new}\n"


class PickTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.source = Path(self.tmp.name) / "source"
        self.patches = Path(self.tmp.name) / "patches"
        self.source.mkdir()
        self.patches.mkdir()
        self.also = sorted(picker.ALSO)
        self.have(*self.also)

    def have(self, *names):
        for name in names:
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n")

    def plain(self, *names):
        """What the plain group holds: these tests and the ones that always run, in the order the picker lists them."""
        return sorted([*names, *self.also])

    def patch(self, name, *diffs):
        (self.patches / name).write_text("".join(diffs))

    def pick(self):
        return picker.pick(self.source, self.patches)

    def test_runs_the_tests_patches_add_or_change_and_nothing_else(self):
        self.have("server/added.test.ts", "src/changed.test.tsx", "server/untouched.test.ts", "server/helper.ts")
        self.patch("0001-a.patch", new_file("server/added.test.ts"), new_file("server/helper.ts"))
        self.patch("0002-b.patch", changed_file("src/changed.test.tsx"))
        plain, running_server, left_out = self.pick()
        self.assertEqual(plain, self.plain("server/added.test.ts", "src/changed.test.tsx"))
        self.assertEqual((running_server, left_out), ([], []))

    def test_files_that_start_a_server_are_their_own_group(self):
        self.have("server/handoff.e2e.test.ts", "server/plain.test.ts")
        self.patch("0001-a.patch", new_file("server/handoff.e2e.test.ts"), new_file("server/plain.test.ts"))
        plain, running_server, _ = self.pick()
        self.assertEqual(running_server, ["server/handoff.e2e.test.ts"])
        self.assertNotIn("server/handoff.e2e.test.ts", plain)

    def test_leaves_out_what_needs_chrome_or_the_image_tools_and_says_why(self):
        self.have("src/components/Preview.browser.test.ts", "server/rich-generation.e2e.test.ts", "server/kept.test.ts")
        self.patch("0001-a.patch", new_file("src/components/Preview.browser.test.ts"), new_file("server/rich-generation.e2e.test.ts"),
                   new_file("server/kept.test.ts"))
        plain, running_server, left_out = self.pick()
        self.assertEqual((plain, running_server), (self.plain("server/kept.test.ts"), []))
        self.assertEqual([name for name, _ in left_out], ["server/rich-generation.e2e.test.ts", "src/components/Preview.browser.test.ts"])
        self.assertTrue(all(reason for _, reason in left_out))

    def test_a_removed_test_file_is_not_run(self):
        self.patch("0001-a.patch", removed_file("server/gone.test.ts"))
        self.assertEqual(self.pick(), (self.plain(), [], []))

    def test_a_renamed_test_file_runs_under_its_new_name(self):
        self.have("server/new-name.test.ts")
        self.patch("0001-a.patch", renamed_file("server/old-name.test.ts", "server/new-name.test.ts"))
        self.assertEqual(self.pick()[0], self.plain("server/new-name.test.ts"))

    def test_a_test_two_patches_touch_runs_once(self):
        self.have("server/both.test.ts")
        self.patch("0001-a.patch", new_file("server/both.test.ts"))
        self.patch("0002-b.patch", changed_file("server/both.test.ts"))
        self.assertEqual(self.pick()[0].count("server/both.test.ts"), 1)

    def test_refuses_when_upstream_lost_a_test_the_list_names(self):
        (self.source / self.also[0]).unlink()
        self.patch("0001-a.patch", new_file("server/added.test.ts"))
        with self.assertRaises(SystemExit) as raised:
            self.pick()
        self.assertIn(self.also[0], str(raised.exception))

    def test_finds_the_tests_when_the_source_lies_inside_another_repository(self):
        subprocess.run(["git", "init", "-q", self.tmp.name], check=True)
        self.have("server/added.test.ts")
        self.patch("0001-a.patch", new_file("server/added.test.ts"))
        self.assertEqual(self.pick()[0], self.plain("server/added.test.ts"))

    def test_refuses_an_empty_patches_folder(self):
        with self.assertRaises(SystemExit):
            self.pick()

    def test_writes_the_two_lists_for_the_workflow(self):
        self.have("server/added.test.ts", "server/started.e2e.test.ts")
        self.patch("0001-a.patch", new_file("server/added.test.ts"), new_file("server/started.e2e.test.ts"))
        out = Path(self.tmp.name) / "out"
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            status = picker.main(["--source", str(self.source), "--patches", str(self.patches), "--write", str(out)])
        self.assertEqual(status, 0)
        self.assertIn(f"{len(self.plain('server/added.test.ts'))} plain test files, 1 that start a server", printed.getvalue())
        self.assertEqual((out / "plain.txt").read_text(), "".join(f"{name}\n" for name in self.plain("server/added.test.ts")))
        self.assertEqual((out / "running-server.txt").read_text(), "server/started.e2e.test.ts\n")


if __name__ == "__main__":
    unittest.main()
