"""The public protocol follows the scheme of NEXTCLOUD_PUBLIC_URL (pipeline unattended-pipeline/260).

Up to 0.2.8 the add-on always treated the public URL as https: overwriteprotocol, the
X-Forwarded-Proto that nginx sends to Collabora, the FastCGI HTTPS parameter and coolwsd's
ssl.termination. With an http public URL, login over http looped back to the login page (the
session cookie is Secure) and documents did not open (`Invalid WOPI proof`).

init-env now writes PUBLIC_PROTO (http or https) to /run/woow-office/env and every one of those
places uses it. An https URL, or a scheme that is neither http nor https, gives exactly what 0.2.8
gave. The scheme is compared without regard to case.

The real scripts run with stubbed commands in a temp directory. The PHP tests need `php` on PATH
(the CI runner has it); without it they are skipped, except under CI where they fail.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
RC = BASE / 'rootfs/etc/s6-overlay/s6-rc.d'
SYSTEM_CONFIG = BASE / 'rootfs/usr/local/share/woow-office/nextcloud-system-config.php'


def run_script(script, env_lines, stubs, prefixes, root):
    """Run a run script with its absolute paths moved under root and commands stubbed."""
    bindir = root / 'bin'
    bindir.mkdir(exist_ok=True)
    for name, body in stubs.items():
        p = bindir / name
        p.write_text(f'#!/bin/sh\n{body}\nexit 0\n')
        p.chmod(0o700)
    envdir = root / 'run/woow-office'
    envdir.mkdir(parents=True, exist_ok=True)
    if env_lines is not None:
        (envdir / 'env').write_text('\n'.join(env_lines + ['']))
    text = script.read_text()
    for prefix in prefixes:
        text = text.replace(prefix, str(root) + prefix)
    text = text.replace('#!/command/with-contenv bash', '#!/bin/bash')
    test_script = root / 'script.sh'
    test_script.write_text(text)
    log = root / 'calls'
    env = dict(os.environ, PATH=f'{bindir}:/usr/bin:/bin', CALL_LOG=str(log))
    result = subprocess.run(['/bin/bash', str(test_script)], env=env, capture_output=True, text=True, timeout=20)
    calls = log.read_text().splitlines() if log.exists() else []
    return result, calls


def env_for(proto):
    url = f'{proto}://cloud.example.invalid'
    return [f"PUBLIC_URL='{url}'", "PUBLIC_HOST='cloud.example.invalid'", f"PUBLIC_PROTO='{proto}'",
            "HA_PUBLIC_URL='https://ha.example.invalid'", "ENABLE_COLLABORA='true'",
            "COLLABORA_ADMIN_USER='synthetic'", "COLLABORA_ADMIN_PASS='synthetic'"]


class InitEnv(unittest.TestCase):
    def env_file(self, public_url):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for d in ['run/postgresql', 'run/redis', 'data/postgres', 'data/redis']:
                (root / d).mkdir(parents=True)
            stubs = {
                'woow-options': f'if [ "$1" = NEXTCLOUD_PUBLIC_URL ]; then echo "{public_url}"; else echo "$2"; fi',
                'openssl': 'echo generated', 'chown': ':', 'chmod': ':', 'find': ':',
            }
            # /etc/php: init-env writes the PHP limits there (0.2.12).
            result, _ = run_script(RC / 'init-env/run', None, stubs, ['/data', '/run', '/share', '/etc/php'], root)
            self.assertEqual(result.returncode, 0, result.stderr)
            out = subprocess.run(['/bin/bash', '-c', 'source "$1"; printf "%s\\n%s\\n%s\\n" "$PUBLIC_PROTO" "$PUBLIC_URL" "$PUBLIC_HOST"',
                                  '--', str(root / 'run/woow-office/env')], capture_output=True, text=True, check=True)
            return out.stdout.splitlines()

    def test_http_url(self):
        self.assertEqual(self.env_file('http://192.168.1.15:8000/'),
                         ['http', 'http://192.168.1.15:8000', '192.168.1.15:8000'])

    def test_https_url(self):
        self.assertEqual(self.env_file('https://cloud.example.invalid'),
                         ['https', 'https://cloud.example.invalid', 'cloud.example.invalid'])

    def test_scheme_is_compared_without_case(self):
        self.assertEqual(self.env_file('HTTP://Cloud.example.invalid')[0], 'http')
        self.assertEqual(self.env_file('HTTP://Cloud.example.invalid')[2], 'Cloud.example.invalid')
        self.assertEqual(self.env_file('Https://cloud.example.invalid')[0], 'https')
        self.assertEqual(self.env_file('Https://cloud.example.invalid')[2], 'cloud.example.invalid')

    def test_unknown_scheme_is_https_as_before(self):
        self.assertEqual(self.env_file('ftp://cloud.example.invalid')[0], 'https')
        self.assertEqual(self.env_file('cloud.example.invalid')[0], 'https')
        self.assertEqual(self.env_file('httpx://cloud.example.invalid')[0], 'https')


class Nginx(unittest.TestCase):
    def config(self, proto):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result, calls = run_script(RC / 'init-nginx-config/run', env_for(proto),
                                       {'nginx': 'printf "nginx:%s\\n" "$*" >> "$CALL_LOG"'},
                                       ['/run', '/etc/nginx', '/var/lib/nginx'], root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(calls, ['nginx:-t'])
            return (root / 'etc/nginx/conf.d/nextcloud-office.conf').read_text()

    def lines(self, text, key):
        return [line.strip() for line in text.splitlines() if key in line]

    def test_https(self):
        text = self.config('https')
        self.assertEqual(self.lines(text, 'X-Forwarded-Proto'), ['proxy_set_header X-Forwarded-Proto https;'] * 3)
        self.assertEqual(self.lines(text, 'fastcgi_param HTTPS'), ['fastcgi_param HTTPS on;'])

    def test_http(self):
        text = self.config('http')
        self.assertEqual(self.lines(text, 'X-Forwarded-Proto'), ['proxy_set_header X-Forwarded-Proto http;'] * 3)
        self.assertEqual(self.lines(text, 'fastcgi_param HTTPS'), ['fastcgi_param HTTPS off;'])


class Coolwsd(unittest.TestCase):
    def coolwsd_args(self, proto):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result, calls = run_script(RC / 'svc-coolwsd/run', env_for(proto),
                                       {'woow-coolwsd-run': 'for a in "$@"; do printf "arg:%s\\n" "$a" >> "$CALL_LOG"; done',
                                        'chown': ':'},
                                       ['/run', '/data', '/var/cache'], root)
            self.assertEqual(result.returncode, 0, result.stderr)
            return [c[4:] for c in calls if c.startswith('arg:--o:ssl.')]

    def coolconfig(self, proto):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result, calls = run_script(RC / 'init-collabora-config/run', env_for(proto),
                                       {'coolconfig': 'printf "coolconfig %s\\n" "$*" >> "$CALL_LOG"', 'systemctl': ':'},
                                       ['/run'], root)
            self.assertEqual(result.returncode, 0, result.stderr)
            return [c for c in calls if 'ssl.' in c]

    def test_https(self):
        self.assertEqual(self.coolwsd_args('https'), ['--o:ssl.enable=false', '--o:ssl.termination=true'])
        self.assertEqual(self.coolconfig('https'), ['coolconfig set ssl.enable false', 'coolconfig set ssl.termination true'])

    def test_http(self):
        self.assertEqual(self.coolwsd_args('http'), ['--o:ssl.enable=false', '--o:ssl.termination=false'])
        self.assertEqual(self.coolconfig('http'), ['coolconfig set ssl.enable false', 'coolconfig set ssl.termination false'])


class InitNextcloudConfig(unittest.TestCase):
    def test_public_proto_is_passed_to_the_system_config_writer(self):
        text = (RC / 'init-nextcloud-config/run').read_text()
        line = next(l for l in text.splitlines() if 'PUBLIC_URL="$PUBLIC_URL"' in l)
        self.assertIn('PUBLIC_PROTO="$PUBLIC_PROTO"', line)


def find_php():
    php = shutil.which('php')
    if php is None and os.environ.get('CI'):
        raise AssertionError('php is required on the CI runner for test-public-proto.py')
    return php


@unittest.skipIf(find_php() is None, 'php not on PATH')
class SystemConfigWriter(unittest.TestCase):
    ENV = {'PUBLIC_HOST': 'cloud.example.invalid', 'DEFAULT_PHONE_REGION': 'TW', 'DB_PASS': 'synthetic'}

    def write(self, config, proto):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / 'config.php'
            f.write_text(f'<?php\n$CONFIG = {config};\n')
            env = dict(os.environ, **self.ENV)
            env.pop('PUBLIC_PROTO', None)
            if proto is not None:
                env.update(PUBLIC_PROTO=proto, PUBLIC_URL=f'{proto}://cloud.example.invalid')
            else:
                env.update(PUBLIC_URL='https://cloud.example.invalid')
            result = subprocess.run([find_php(), str(SYSTEM_CONFIG), str(f)], env=env,
                                    capture_output=True, text=True, timeout=20)
            if result.returncode != 0:
                return result, None
            dump = subprocess.run([find_php(), '-r', 'include $argv[1]; echo json_encode($CONFIG);', '--', str(f)],
                                  capture_output=True, text=True, timeout=20, check=True)
            return result, json.loads(dump.stdout)

    def test_overwriteprotocol_follows_the_public_url(self):
        for proto in ['http', 'https']:
            result, c = self.write("['version' => '1']", proto)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(c['overwriteprotocol'], proto)
            self.assertEqual(c['overwrite.cli.url'], f'{proto}://cloud.example.invalid')

    def test_switching_back_and_forth_rewrites_it_on_the_next_boot(self):
        _, c = self.write("['version' => '1', 'overwriteprotocol' => 'https']", 'http')
        self.assertEqual(c['overwriteprotocol'], 'http')
        _, c = self.write("['version' => '1', 'overwriteprotocol' => 'http']", 'https')
        self.assertEqual(c['overwriteprotocol'], 'https')

    def test_unset_public_proto_is_an_error_like_the_other_values(self):
        result, _ = self.write("['version' => '1']", None)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('PUBLIC_PROTO is not set', result.stderr)


if __name__ == '__main__':
    unittest.main()
