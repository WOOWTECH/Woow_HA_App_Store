import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('release_inputs', Path(__file__).with_name('check-release-inputs.py'))
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class ReleaseInputs(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.write(['amd64', 'aarch64'], ['amd64', 'aarch64'])
        self.image = [{'Architecture': 'amd64', 'Config': {'Labels': {
            'io.hass.version': '0.1.7-rc.4', 'org.opencontainers.image.version': '0.1.7-rc.4'}}}]

    def write(self, lock_arches, config_arches, version='0.1.7-rc.4'):
        (self.root / 'source.lock.json').write_text(json.dumps({'version': '0.1.7-rc.4', 'arch': lock_arches}))
        (self.root / 'config.yaml').write_text(
            f'version: "{version}"\narch: [{", ".join(config_arches)}]\nstage: stable\n')

    def test_only_one_explicit_stable_stage(self):
        manifest = self.root / 'config.yaml'
        prefix = manifest.read_text().split('stage: stable')[0]
        for bad in ('', 'stage: experimental', 'stage: deprecated', 'stage: beta',
                    'stage: stable\nstage: experimental', 'stage: stable\nstage: stable',
                    'stage: stable\n"stage": experimental', 'stage: stable\nstage : experimental'):
            with self.subTest(stage=bad):
                manifest.write_text(prefix + bad + '\n')
                with self.assertRaisesRegex(ValueError, 'stage'):
                    release.check(self.root)

    def test_store_metadata(self):
        import subprocess
        import sys
        root = Path(__file__).resolve().parents[1]
        target = self.root / 'store'
        subprocess.run([sys.executable, str(root / 'scripts/prepare-store-distribution.py'),
                        '--destination', str(target), '--repository-url',
                        'https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on'],
                       check=True, stdout=subprocess.DEVNULL)
        config = (target / 'woowtechbot/config.yaml').read_text()
        self.assertEqual(config, (root / 'config.yaml').read_text())
        self.assertIn('stage: stable', config.splitlines())
        for rel in ('README.md', 'woowtechbot/README.md', 'woowtechbot/DOCS.md'):
            with self.subTest(file=rel):
                self.assertNotRegex((target / rel).read_text(), '(?i)experimental|實驗性|实验性')

    def test_matching_version(self):
        self.assertEqual(release.check(self.root, self.image), '0.1.7-rc.4')

    def test_matching_version_aarch64(self):
        self.image[0]['Architecture'] = 'arm64'
        self.assertEqual(release.check(self.root, self.image, 'aarch64'), '0.1.7-rc.4')

    def test_development_version_cannot_publish(self):
        self.assertEqual(release.check(self.root, for_publish=True), '0.1.7-rc.4')
        for name in ('source.lock.json', 'config.yaml'):
            path = self.root / name
            path.write_text(path.read_text().replace('0.1.7-rc.4', '0.1.7-dev.207'))
        for arch in ('amd64', 'aarch64'):
            self.assertEqual(release.check(self.root, arch=arch), '0.1.7-dev.207')
            with self.assertRaisesRegex(ValueError, 'local only'):
                release.check(self.root, arch=arch, for_publish=True)

    def test_stale_manifest(self):
        self.write(['amd64', 'aarch64'], ['amd64', 'aarch64'], version='0.1.7-rc.3')
        with self.assertRaisesRegex(ValueError, 'disagree'):
            release.check(self.root)

    def test_stale_ha_label_with_current_oci_label(self):
        self.image[0]['Config']['Labels']['io.hass.version'] = '0.1.7-rc.3'
        with self.assertRaisesRegex(ValueError, 'both match'):
            release.check(self.root, self.image)

    def test_missing_labels(self):
        self.image[0]['Config']['Labels'] = None
        with self.assertRaisesRegex(ValueError, 'both match'):
            release.check(self.root, self.image)

    def test_wrong_architecture(self):
        self.image[0]['Architecture'] = 'arm64'
        with self.assertRaisesRegex(ValueError, 'architecture mismatch'):
            release.check(self.root, self.image)

    def test_aarch64_expected_but_amd64_image(self):
        with self.assertRaisesRegex(ValueError, 'architecture mismatch'):
            release.check(self.root, self.image, 'aarch64')

    def test_architecture_not_in_lock(self):
        self.write(['amd64'], ['amd64'])
        with self.assertRaisesRegex(ValueError, 'unverified architecture'):
            release.check(self.root, arch='aarch64')

    def test_docker_architecture_name_is_not_a_home_assistant_name(self):
        self.write(['amd64', 'arm64'], ['amd64', 'arm64'])
        with self.assertRaisesRegex(ValueError, 'unverified architecture'):
            release.check(self.root)

    def test_manifest_and_lock_architectures_disagree(self):
        self.write(['amd64', 'aarch64'], ['amd64'])
        with self.assertRaisesRegex(ValueError, 'architectures disagree'):
            release.check(self.root)

    def test_lock_architecture_must_be_a_list(self):
        self.write('amd64', ['amd64'])
        with self.assertRaisesRegex(ValueError, 'unverified architecture'):
            release.check(self.root)


if __name__ == '__main__':
    unittest.main()
