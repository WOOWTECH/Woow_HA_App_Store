#!/usr/bin/env python3
"""The aarch64 Dockerfiles repeat the add-on layer of the amd64 Dockerfile.

Dockerfile.aarch64 (full) and Dockerfile.aarch64-lite (no tool layer) must stay identical to
Dockerfile from the add-on layer down, except for the io.hass.arch label and, in the full
image, the multiarch directory of the espeak-ng data. Otherwise a new add-on file or setting
would reach only some of the images.
"""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
MARKER = 'RUN groupadd --system woow-mcp'


def normalized(text, arch, multiarch):
    return (text[text.index(MARKER):]
            .replace(f'io.hass.arch="{arch}"', 'io.hass.arch="<arch>"')
            .replace(f'/usr/lib/{multiarch}/espeak-ng-data', '/usr/lib/<multiarch>/espeak-ng-data'))


def layer(name):
    text = (ROOT / name).read_text()
    arch, multiarch = ('amd64', 'x86_64-linux-gnu') if name == 'Dockerfile' else ('aarch64', 'aarch64-linux-gnu')
    return normalized(text, arch, multiarch)


class DockerfileParity(unittest.TestCase):
    def test_amd64_layer_is_normalizable(self):
        self.assertIn('io.hass.arch="<arch>"', layer('Dockerfile'))

    def test_full_aarch64_layer_is_identical(self):
        self.assertEqual(layer('Dockerfile'), layer('Dockerfile.aarch64'))

    def test_lite_layer_is_identical_apart_from_the_tool_steps(self):
        # The Lite image has no espeak-ng or conda checks, so compare only the part after them.
        marker = 'RUN groupadd --system woow-mcp'
        full = layer('Dockerfile.aarch64')
        lite = layer('Dockerfile.aarch64-lite')
        self.assertEqual(full[full.index(marker):], lite[lite.index(marker):])

    def test_a_missing_copy_is_detected(self):
        text = (ROOT / 'Dockerfile.aarch64').read_text()
        changed = text.replace('COPY addon/mail-settings.cjs /opt/omb-addon/\n', '')
        self.assertNotEqual(text, changed)
        self.assertNotEqual(layer('Dockerfile'), normalized(changed, 'aarch64', 'aarch64-linux-gnu'))

    def test_full_aarch64_image_has_its_own_architecture_checks(self):
        text = (ROOT / 'Dockerfile.aarch64').read_text()
        self.assertIn('/usr/lib/aarch64-linux-gnu/espeak-ng-data', text)
        self.assertNotIn('x86_64', text)
        self.assertNotIn('amd64', text.replace('# aarch64', ''))

    def test_lite_has_no_tool_layer(self):
        code = '\n'.join(line for line in (ROOT / 'Dockerfile.aarch64-lite').read_text().splitlines()
                         if not line.lstrip().startswith('#'))
        for needle in ('TOOLS_IMAGE', 'omb-tools', 'espeak', '/opt/woowtechbot'):
            self.assertNotIn(needle, code)
        self.assertIn('FROM ${APP_IMAGE}', code)


if __name__ == '__main__':
    unittest.main()
