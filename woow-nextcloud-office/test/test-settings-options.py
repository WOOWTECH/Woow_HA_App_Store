"""Settings parity (0.2.12): PHP limits, public URL without a WOOWTECH default, translations.

- PHP_MEMORY_LIMIT (512M|1G|2G) and PHP_UPLOAD_LIMIT (512M..16G) are written by init-env to
  zz-woow-options.ini for php-fpm and the CLI. The defaults are what the image ran with before 0.2.12
  (99-woow-nextcloud-office.ini: memory_limit 1024M, upload 16G), so an upgrade changes nothing.
- NEXTCLOUD_PUBLIC_URL and HA_PUBLIC_URL have no default any more. An empty public URL becomes the
  Home Assistant host's LAN address with the host port of 8000/tcp (Supervisor API), or
  http://homeassistant.local:18080 when the API has no answer.
- translations/en.yaml and zh-Hant.yaml name and describe every option and the port.

The real init-env runs with stubbed commands in a temp directory (same approach as test-init-env.py).
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

BASE = Path(__file__).resolve().parents[1]
SCRIPT = BASE / 'rootfs/etc/s6-overlay/s6-rc.d/init-env/run'
WOOW_OPTIONS = BASE / 'rootfs/usr/local/bin/woow-options'
CONFIG = yaml.safe_load((BASE / 'config.yaml').read_text())

NETWORK_INFO = ('{"result":"ok","data":{"interfaces":['
                '{"interface":"wlan0","primary":false,"ipv4":{"address":["10.9.9.9/24"]}},'
                '{"interface":"eth0","primary":true,"ipv4":{"address":["192.168.1.52/24"]}}]}}')
ADDON_INFO = '{"result":"ok","data":{"network":{"8000/tcp":28000}}}'


def run_init_env(options, supervisor=None, options_json=None):
    """Run init-env with the given options; supervisor = (network/info, addons/self/info) bodies or None.

    options_json: instead of the woow-options stub, write this dict to /data/options.json and use the real
    woow-options helper on it."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bindir = root / 'bin'
        bindir.mkdir()
        lines = ['case "$1" in']
        for key, value in options.items():
            lines.append(f'  {key}) printf "%s\\n" "{value}" ;;')
        lines.append('  *) printf "%s\\n" "$2" ;;')
        lines.append('esac')
        stubs = {
            'woow-options': '\n'.join(lines),
            'openssl': 'echo generated',
            'chown': ':', 'chmod': ':', 'find': ':',
        }
        if supervisor is not None:
            network, addon = supervisor
            (root / 'network.json').write_text(network)
            (root / 'addon.json').write_text(addon)
            stubs['curl'] = ('printf "curl %s\\n" "$*" >> "$CALL_LOG"\n'
                             'case "$*" in\n'
                             f'  *http://supervisor/network/info*) cat "{root}/network.json" ;;\n'
                             f'  *http://supervisor/addons/self/info*) cat "{root}/addon.json" ;;\n'
                             '  *) exit 22 ;;\n'
                             'esac')
        else:
            stubs['curl'] = 'printf "curl %s\\n" "$*" >> "$CALL_LOG"; exit 7'
        for name, body in stubs.items():
            p = bindir / name
            p.write_text(f'#!/bin/sh\n{body}\n')
            p.chmod(0o700)
        for d in ['run/postgresql', 'run/redis', 'data/postgres', 'data/redis']:
            (root / d).mkdir(parents=True)
        if options_json is not None:
            (root / 'data/options.json').write_text(json.dumps(options_json))
            helper = bindir / 'woow-options'
            helper.write_text(WOOW_OPTIONS.read_text().replace('/data/options.json', str(root / 'data/options.json')))
            helper.chmod(0o700)
        text = SCRIPT.read_text()
        for prefix in ['/data', '/run', '/share', '/etc/php']:
            text = text.replace(prefix, str(root) + prefix)
        text = text.replace('#!/command/with-contenv bash', '#!/bin/bash')
        (root / 'init.sh').write_text(text)
        log = root / 'calls'
        env = dict(os.environ, PATH=f'{bindir}:/usr/bin:/bin', CALL_LOG=str(log))
        env.pop('SUPERVISOR_TOKEN', None)
        if supervisor is not None:
            env['SUPERVISOR_TOKEN'] = 'synthetic-token'
        result = subprocess.run(['/bin/bash', str(root / 'init.sh')], env=env,
                                capture_output=True, text=True, timeout=30)
        values = {}
        if result.returncode == 0:
            out = subprocess.run(
                ['/bin/bash', '-c', 'source "$1"; printf "%s\\n" "$PUBLIC_URL" "$PUBLIC_HOST" "$PUBLIC_PROTO" "$HA_PUBLIC_URL" "$DEFAULT_PHONE_REGION"',
                 '--', str(root / 'run/woow-office/env')], capture_output=True, text=True, check=True)
            values = dict(zip(['PUBLIC_URL', 'PUBLIC_HOST', 'PUBLIC_PROTO', 'HA_PUBLIC_URL', 'DEFAULT_PHONE_REGION'],
                              out.stdout.split('\n')))
        ini = {sapi: (root / f'etc/php/8.4/{sapi}/conf.d/zz-woow-options.ini').read_text()
               if (root / f'etc/php/8.4/{sapi}/conf.d/zz-woow-options.ini').exists() else None
               for sapi in ('cli', 'fpm')}
        calls = log.read_text().splitlines() if log.exists() else []
        return result, values, ini, calls


class PublicUrl(unittest.TestCase):
    def test_saved_public_url_is_used_unchanged(self):
        result, values, _, calls = run_init_env({'NEXTCLOUD_PUBLIC_URL': 'https://cloud.example.invalid/',
                                                 'HA_PUBLIC_URL': 'https://ha.example.invalid/'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(values['PUBLIC_URL'], 'https://cloud.example.invalid')
        self.assertEqual(values['PUBLIC_HOST'], 'cloud.example.invalid')
        self.assertEqual(values['PUBLIC_PROTO'], 'https')
        self.assertEqual(values['HA_PUBLIC_URL'], 'https://ha.example.invalid')
        self.assertEqual(calls, [], 'no Supervisor call when the public URL is set')

    def test_empty_public_url_uses_the_lan_address_and_published_port(self):
        result, values, _, calls = run_init_env({}, supervisor=(NETWORK_INFO, ADDON_INFO))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(values['PUBLIC_URL'], 'http://192.168.1.52:28000')
        self.assertEqual(values['PUBLIC_HOST'], '192.168.1.52:28000')
        self.assertEqual(values['PUBLIC_PROTO'], 'http')
        self.assertEqual(values['HA_PUBLIC_URL'], '')
        self.assertIn('LAN only', result.stdout)
        self.assertTrue(all('Authorization: Bearer synthetic-token' in c for c in calls), calls)

    def test_no_supervisor_answer_falls_back_to_homeassistant_local(self):
        result, values, _, _ = run_init_env({}, supervisor=('not json', '{"data":{"network":{"8000/tcp":null}}}'))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(values['PUBLIC_URL'], 'http://homeassistant.local:18080')

    def test_without_a_supervisor_token_nothing_is_asked(self):
        result, values, _, calls = run_init_env({})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(values['PUBLIC_URL'], 'http://homeassistant.local:18080')
        self.assertEqual(calls, [])

    def test_no_woowtech_host_is_left_as_a_default(self):
        text = SCRIPT.read_text() + (BASE / 'config.yaml').read_text()
        for host in ('woowtech-nextcloud.woowtech.io', 'woowtech-ha.woowtech.io'):
            self.assertNotIn(host, text)
        self.assertNotIn('NEXTCLOUD_PUBLIC_URL', CONFIG['options'])
        self.assertNotIn('HA_PUBLIC_URL', CONFIG['options'])
        # Optional now; Supervisor refused a save without it while it was required, so installs keep theirs.
        self.assertEqual(CONFIG['schema']['NEXTCLOUD_PUBLIC_URL'], 'url?')
        self.assertEqual(CONFIG['schema']['HA_PUBLIC_URL'], 'url?')


class PhpLimits(unittest.TestCase):
    def test_defaults_are_what_the_image_ran_with(self):
        self.assertEqual(CONFIG['options']['PHP_MEMORY_LIMIT'], '1G')
        self.assertEqual(CONFIG['options']['PHP_UPLOAD_LIMIT'], '16G')
        self.assertEqual(CONFIG['schema']['PHP_MEMORY_LIMIT'], 'list(512M|1G|2G)')
        self.assertEqual(CONFIG['schema']['PHP_UPLOAD_LIMIT'], 'list(512M|1G|2G|4G|8G|16G)')
        docker = (BASE / 'Dockerfile').read_text()
        self.assertIn('memory_limit=1024M', docker)
        self.assertIn('upload_max_filesize=16G', docker)
        result, _, ini, _ = run_init_env({'NEXTCLOUD_PUBLIC_URL': 'https://cloud.example.invalid'})
        self.assertEqual(result.returncode, 0, result.stderr)
        for sapi in ('cli', 'fpm'):
            self.assertEqual(ini[sapi], 'memory_limit=1G\nupload_max_filesize=16G\npost_max_size=16G\n', sapi)

    def test_options_are_written_for_fpm_and_cli(self):
        result, _, ini, _ = run_init_env({'NEXTCLOUD_PUBLIC_URL': 'https://cloud.example.invalid',
                                          'PHP_MEMORY_LIMIT': '2G', 'PHP_UPLOAD_LIMIT': '4G'})
        self.assertEqual(result.returncode, 0, result.stderr)
        for sapi in ('cli', 'fpm'):
            self.assertEqual(ini[sapi], 'memory_limit=2G\nupload_max_filesize=4G\npost_max_size=4G\n', sapi)

    def test_values_outside_the_lists_fall_back_to_the_defaults(self):
        result, _, ini, _ = run_init_env({'NEXTCLOUD_PUBLIC_URL': 'https://cloud.example.invalid',
                                          'PHP_MEMORY_LIMIT': '-1', 'PHP_UPLOAD_LIMIT': '1T'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('PHP_MEMORY_LIMIT', result.stderr)
        self.assertIn('PHP_UPLOAD_LIMIT', result.stderr)
        self.assertEqual(ini['fpm'], 'memory_limit=1G\nupload_max_filesize=16G\npost_max_size=16G\n')

    def test_options_file_sorts_after_the_image_defaults(self):
        # PHP reads conf.d in byte order (php_alphasort, C collation): later files win.
        self.assertLess('99-woow-nextcloud-office.ini', 'zz-woow-options.ini')


class DefaultPhoneRegion(unittest.TestCase):
    """0.2.14: DEFAULT_PHONE_REGION follows the PaaS rule (nextcloud.defaultPhoneRegion, format region_code).

    Two ASCII letters, made upper case; empty is TW as on PaaS. Anything else is not written to config.php:
    init-env warns and uses TW. The schema stays str? (a match() pattern would make Supervisor refuse to
    start an install that saved another value before 0.2.14).
    """
    URL = {'NEXTCLOUD_PUBLIC_URL': 'https://cloud.example.invalid'}

    def region(self, value=None, options_json=None):
        options = dict(self.URL) if value is None else dict(self.URL, DEFAULT_PHONE_REGION=value)
        result, values, _, _ = run_init_env(options, options_json=options_json)
        self.assertEqual(result.returncode, 0, result.stderr)
        return values['DEFAULT_PHONE_REGION'], result.stderr

    def test_valid_codes_are_used_in_upper_case(self):
        for raw, want in {'TW': 'TW', 'JP': 'JP', 'us': 'US', ' Tw ': 'TW'}.items():
            with self.subTest(raw=raw):
                self.assertEqual(self.region(raw), (want, ''))

    def test_empty_or_missing_is_tw(self):
        self.assertEqual(self.region(), ('TW', ''))
        self.assertEqual(self.region('', options_json=dict(self.URL, DEFAULT_PHONE_REGION='')), ('TW', ''))
        self.assertEqual(self.region(None, options_json=dict(self.URL)), ('TW', ''))

    def test_anything_else_warns_and_uses_tw(self):
        for raw in ('Taiwan', 'T', 'TWN', 'T1', "T'", 'T W', '\u00c4\u00d6', "x'; touch /tmp/x; '"):
            with self.subTest(raw=raw):
                region, stderr = self.region(None, options_json=dict(self.URL, DEFAULT_PHONE_REGION=raw))
                self.assertEqual(region, 'TW')
                self.assertIn('DEFAULT_PHONE_REGION', stderr)

    def test_schema_stays_optional_text_with_default_tw(self):
        self.assertEqual(CONFIG['schema']['DEFAULT_PHONE_REGION'], 'str?')
        self.assertEqual(CONFIG['options']['DEFAULT_PHONE_REGION'], 'TW')


# Removed in 0.2.12: options the add-on never read. TZ and trusted_* had options defaults up to 0.2.11, so the
# Store's upgrade comparison calls their removal option-removed; the others were schema-only (schema-removed).
REMOVED = {'TZ': 'option-removed', 'trusted_domains': 'option-removed', 'trusted_proxies': 'option-removed',
           'SMTP_HOST': 'schema-removed', 'SMTP_SECURE': 'schema-removed', 'SMTP_PORT': 'schema-removed',
           'SMTP_AUTH': 'schema-removed', 'SMTP_AUTHTYPE': 'schema-removed', 'SMTP_USER': 'schema-removed',
           'SMTP_PASS': 'schema-removed', 'MAIL_FROM_ADDRESS': 'schema-removed', 'MAIL_DOMAIN': 'schema-removed'}


class RemovedOptions(unittest.TestCase):
    """Installs that saved the removed options keep starting.

    Supervisor validates the saved options against the new version's schema before it writes options.json:
    an option the schema no longer declares is left out with a warning ("Option '...' does not exist in the
    schema", supervisor/apps/options.py), never an error, and the update check (test_update_schema) uses the
    same validation. The 0.2.11 -> 0.2.12 upgrade test (upgrade-check/options.yaml) started the comparison
    target with them set; the image smoke test keeps a few in options.json. Here: config, translations, the upgrade notes, and
    init-env with the real woow-options on an options.json that still has them.
    """

    def test_gone_from_config_and_translations(self):
        for key in REMOVED:
            self.assertNotIn(key, CONFIG['schema'])
            self.assertNotIn(key, CONFIG['options'])
            for lang in ('en', 'zh-Hant'):
                conf = yaml.safe_load((BASE / f'translations/{lang}.yaml').read_text())['configuration']
                self.assertNotIn(key, conf, lang)

    def test_declared_in_the_upgrade_notes(self):
        notes = yaml.safe_load((BASE / 'upgrade-notes.yaml').read_text())
        # 0.2.12 removed them; later versions declare only their own breaking changes.
        breaking = notes['0.2.12']['breaking']
        declared = {entry['key']: entry['change'] for entry in breaking}
        self.assertEqual(declared, REMOVED)
        for entry in breaking:
            self.assertTrue(str(entry.get('migration', '')).strip(), entry['key'])

    def test_init_env_ignores_them_in_options_json(self):
        saved = {'TZ': 'Asia/Tokyo', 'trusted_domains': ['cloud.example.invalid'], 'trusted_proxies': ['10.0.0.0/8'],
                 'SMTP_HOST': 'smtp.example.invalid', 'SMTP_PORT': 587, 'SMTP_PASS': 'synthetic',
                 'MAIL_DOMAIN': 'example.invalid',
                 'NEXTCLOUD_PUBLIC_URL': 'https://cloud.example.invalid', 'PHP_MEMORY_LIMIT': '2G'}
        result, values, ini, _ = run_init_env({}, options_json=saved)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(values['PUBLIC_URL'], 'https://cloud.example.invalid')
        self.assertEqual(ini['fpm'], 'memory_limit=2G\nupload_max_filesize=16G\npost_max_size=16G\n')


class Translations(unittest.TestCase):
    def test_every_option_and_port_is_named_and_described(self):
        for lang in ('en', 'zh-Hant'):
            data = yaml.safe_load((BASE / f'translations/{lang}.yaml').read_text())
            conf = data['configuration']
            self.assertEqual(set(conf), set(CONFIG['schema']), lang)
            for key, entry in conf.items():
                self.assertTrue(entry.get('name'), f'{lang}: {key} has no name')
                self.assertTrue(entry.get('description'), f'{lang}: {key} has no description')
            self.assertEqual(set(data['network']), set(CONFIG['ports']), lang)

    def test_zh_hant_is_the_file_name_home_assistant_loads(self):
        self.assertFalse((BASE / 'translations/zh-tw.yaml').exists())
        self.assertFalse((BASE / 'translations/zh-TW.yaml').exists())


if __name__ == '__main__':
    unittest.main()
