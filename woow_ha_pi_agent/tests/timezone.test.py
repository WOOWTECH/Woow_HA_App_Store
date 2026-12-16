"""Exercise the add-on's timezone option and the timezone section of the shipped launcher."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "rootfs/etc/s6-overlay/s6-rc.d/pi-web/run"


def config_value(file, path):
    result = subprocess.check_output(
        ["yq", "-o=json", path, str(ROOT / file)], text=True,
    )
    return json.loads(result)


class TimezoneTest(unittest.TestCase):
    def test_fresh_install(self):
        zone = config_value("config.yaml", ".options.timezone")
        self.assertEqual(zone, "Asia/Taipei")
        self.assertEqual(config_value("config.yaml", ".schema.timezone"), "str?")

    def test_displayed_timezone(self):
        for lang in ("en", "zh-Hant"):
            with self.subTest(lang=lang):
                text = config_value(f"translations/{lang}.yaml", ".configuration.timezone.description")
                self.assertIn("Asia/Taipei", text)
                self.assertIn("restart" if lang == "en" else "重啟", text)

    def test_launcher_respects_saved_values(self):
        # Exercise the shipped timezone stanza with a private /etc and a
        # stand-in for the two Bashio configuration calls used by the stanza.
        stanza = RUN.read_text().split("# --- Timezone ---", 1)[1].split("# --- ", 1)[0]
        shell = r"""
set -eu
bashio::config.has_value() { [[ $1 == timezone && -n $SAVED ]]; }
bashio::config() { [[ $1 == timezone ]] && printf '%s' "$SAVED"; }
bashio::log.info() { :; }
bashio::log.warning() { :; }
"""
        for saved, expected in (("Asia/Taipei", "Asia/Taipei"), ("UTC", "UTC"),
                                ("America/New_York", "America/New_York"),
                                ("", "Asia/Tokyo"), ("No/Such_Zone", "Asia/Tokyo")):
            with self.subTest(saved=saved), tempfile.TemporaryDirectory() as folder:
                # Empty or invalid input must retain the inherited timezone.
                command = shell + stanza.replace("/etc/", "./") + '\nprintenv TZ\n'
                zone = subprocess.check_output(
                    ["bash", "-c", command], text=True, cwd=folder,
                    env={"PATH": os.environ["PATH"], "SAVED": saved, "TZ": "Asia/Tokyo"},
                ).strip()
                self.assertEqual(zone, expected)
                localtime = Path(folder) / "localtime"
                zonefile = Path(folder) / "timezone"
                if saved == expected:
                    self.assertTrue(localtime.samefile(Path("/usr/share/zoneinfo") / expected))
                    self.assertEqual(zonefile.read_text().strip(), expected)
                else:
                    self.assertFalse(localtime.is_symlink())
                    self.assertFalse(zonefile.exists())


if __name__ == "__main__":
    unittest.main()
