"""Collabora's admin console is not served on port 8000, the public URL (0.2.11).

Up to 0.2.10 the public server block had a /collabora-admin/ route to Collabora's admin page, sent with
the admin login (COLLABORA_ADMIN_USER/PASS) added by nginx, whatever ENABLE_COLLABORA_ADMIN was.

Now nginx adds no credentials to any request, and port 8000 answers 404 for the console:
- /collabora-admin, /browser/dist/admin/ and /browser/<version hash>/admin/admin*.html, except
  adminIntegratorSettings.html (Nextcloud's Office settings embed it with a WOPI token);
- the admin websocket and metrics (/cool/adminws, /cool/getMetrics). Collabora routes /cool/ on the raw
  request URI, splitting path and query alike (/cool/?adminws) after decoding /cool/0x<hex>, so nginx
  checks $request_uri, for every location (/cool/adminws/../../hosting/x is routed to /hosting/ by nginx).
- any URI containing Collabora's hex form cool/0x<hex>, on the three locations that proxy to Collabora:
  Collabora rewrites it before routing (an undecodable token is dropped), so no list of decoded forms
  can keep up; the editor only uses it with hexify_embedded_urls, which svc-coolwsd keeps off.
Editing (/cool/ websockets, /browser/ files, /hosting/discovery, /hosting/capabilities) is proxied as
before, and Nextcloud's own paths are not affected by the hex rule. ENABLE_COLLABORA_ADMIN decides
whether Collabora's own login works: off leaves the admin username empty (Collabora then refuses every
admin login before it checks any password) in coolwsd.xml and on coolwsd's command line, which outranks
the file, plus a random password; a failed write stops the script. The console stays enabled because
the settings page above needs its admin-bundle.js.

The real scripts run with stubbed commands in a temp directory. No nginx binary is needed: the rendered
configuration is parsed and requests are matched with nginx's location rules (exact, longest prefix,
^~, regexes in order, nested locations); the CI image tests run the same paths against the real nginx.
"""
import base64
import os
import re
import subprocess
import tempfile
import unittest
import urllib.parse
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
RC = BASE / 'rootfs/etc/s6-overlay/s6-rc.d'
ADMIN_USER = 'synthetic-admin'
ADMIN_PASS = 'synthetic-pass-7f3a'
COOLWSD = 'http://127.0.0.1:9980'
HASH = '0123456789abcdef'


def run_script(script, env_lines, stubs, prefixes, dirs=()):
    """Run a run script with its absolute paths moved under a temp root and commands stubbed.

    Returns (result, calls, files): files maps each file the script wrote under the root to its text."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bindir = root / 'bin'
        bindir.mkdir()
        for d in dirs:
            (root / d).mkdir(parents=True)
        for name, body in stubs.items():
            p = bindir / name
            p.write_text(f'#!/bin/sh\n{body}\nexit 0\n')
            p.chmod(0o700)
        envdir = root / 'run/woow-office'
        envdir.mkdir(parents=True)
        (envdir / 'env').write_text('\n'.join(env_lines + ['']))
        text = script.read_text()
        for prefix in prefixes:
            text = text.replace(prefix, str(root) + prefix)
        text = text.replace('#!/command/with-contenv bash', '#!/bin/bash')
        (root / 'script.sh').write_text(text)
        log = root / 'calls'
        env = dict(os.environ, PATH=f'{bindir}:/usr/bin:/bin', CALL_LOG=str(log))
        result = subprocess.run(['/bin/bash', str(root / 'script.sh')], env=env,
                                capture_output=True, text=True, timeout=20)
        calls = log.read_text().splitlines() if log.exists() else []
        own = {root / 'script.sh', log, envdir / 'env'}
        files = {str(p.relative_to(root)): p.read_text() for p in root.rglob('*')
                 if p.is_file() and p.parent != bindir and p not in own}
        return result, calls, files


def env_for(proto, admin):
    lines = [f"PUBLIC_URL='{proto}://cloud.example.invalid'", "PUBLIC_HOST='cloud.example.invalid'",
             f"PUBLIC_PROTO='{proto}'", "HA_PUBLIC_URL='https://ha.example.invalid'", "ENABLE_COLLABORA='true'",
             f"COLLABORA_ADMIN_USER='{ADMIN_USER}'", f"COLLABORA_ADMIN_PASS='{ADMIN_PASS}'"]
    if admin is not None:
        lines.append(f"ENABLE_COLLABORA_ADMIN='{admin}'")
    return lines


# --- a small nginx configuration reader -----------------------------------------------------------

def tokens(text):
    """nginx tokens as (value, quoted); comments dropped, quotes removed."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c == '#':
            j = text.find('\n', i)
            i = n if j < 0 else j + 1
        elif c in '{};':
            out.append((c, False))
            i += 1
        elif c in '"\'':
            j = i + 1
            while text[j] != c:
                j += 2 if text[j] == '\\' else 1
            out.append((text[i + 1:j], True))
            i = j + 1
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in '{};"\'':
                j += 1
            out.append((text[i:j], False))
            i = j
    return out


def parse(text):
    """Directives as [name, args, children]; children is None for a simple directive."""
    top, stack, args = [], [], []
    stack.append(top)
    for value, quoted in tokens(text):
        if not quoted and value == ';':
            stack[-1].append([args[0], args[1:], None])
            args = []
        elif not quoted and value == '{':
            node = [args[0], args[1:], []]
            stack[-1].append(node)
            stack.append(node[2])
            args = []
        elif not quoted and value == '}':
            stack.pop()
        else:
            args.append(value)
    return top


def server(text):
    servers = [d for d in parse(text) if d[0] == 'server']
    assert len(servers) == 1, servers
    return servers[0][2]


def locations(block):
    out = []
    for name, args, children in block:
        if name == 'location':
            mod, arg = (args[0], args[1]) if len(args) == 2 else ('', args[0])
            out.append((mod, arg, children))
    return out


def find(block, uri):
    """(location, final) as ngx_http_core_find_location: final when an exact or regex location decided."""
    locs = locations(block)
    for loc in locs:
        if loc[0] == '=' and loc[1] == uri:
            return loc, True
    prefixes = [loc for loc in locs if loc[0] in ('', '^~') and uri.startswith(loc[1])]
    best = max(prefixes, key=lambda loc: len(loc[1])) if prefixes else None
    chosen = best
    if best is not None and locations(best[2]):
        nested, final = find(best[2], uri)
        if final:
            return nested, True
        chosen = nested or best
    if best is None or best[0] != '^~':
        for loc in locs:
            if loc[0] in ('~', '~*') and re.search(loc[1], uri, re.I if loc[0] == '~*' else 0):
                nested, _ = find(loc[2], uri) if locations(loc[2]) else (None, False)
                return nested or loc, True
    return chosen, False


def nginx_uri(raw):
    """$uri for a raw request URI: no query, percent-decoded, merged slashes, no dot segments."""
    path = urllib.parse.unquote(raw.split('?', 1)[0])
    out = []
    for seg in re.sub('/+', '/', path).split('/')[1:]:
        if seg == '..':
            if out:
                out.pop()
        elif seg != '.':
            out.append(seg)
    return '/' + '/'.join(out)


def if_matches(args, raw):
    """`if ($request_uri ~* "...")`, the only kind of `if` in these configurations."""
    var, op, regex = args[0].lstrip('('), args[1], args[2]
    assert var == '$request_uri' and op in ('~', '~*') and args[3:] == [')'], args
    return re.search(regex, raw, re.I if op == '~*' else 0) is not None


def request_uri(target):
    """$request_uri for a request-target. nginx keeps only the path and query of an absolute-form target
    (GET http://host//cool/x HTTP/1.1 gives //cool/x), and forwards that same string upstream; the method and
    the HTTP version (HEAD, POST, HTTP/1.0) do not change it."""
    m = re.match(r'^[A-Za-z][A-Za-z0-9+.-]*://[^/?#]*(.*)$', target)
    return (m.group(1) or '/') if m else target


def route(block, target):
    """What the server does with a request: ('return', code), ('proxy', upstream), ('fastcgi', ...), ..."""
    raw = request_uri(target)
    for name, args, children in block:  # server-level rewrite phase
        if name == 'if' and if_matches(args, raw):
            return action(children, raw)
    loc, _ = find(block, nginx_uri(raw))
    assert loc is not None, raw
    return action(loc[2], raw)


def action(directives, raw):
    """The location's rewrite phase (`if`, `return`, `rewrite`, in order), then its content handler."""
    for name, args, children in directives:
        if name == 'if' and if_matches(args, raw):
            return action(children, raw)
        if name == 'return':
            return ('return', args[0])
        if name == 'rewrite':
            return ('rewrite', args[1])
    for name, args, _ in directives:
        if name in ('proxy_pass', 'fastcgi_pass'):
            return (name.split('_')[0], args[0])
    return ('static', None)


# --- the paths ------------------------------------------------------------------------------------

ADMIN_PATHS = [
    '/collabora-admin', '/collabora-admin/', '/collabora-admin/admin.html',
    '/browser/dist/admin/', '/browser/dist/admin/admin.html', '/browser/dist/admin/adminSettings.html',
    '/browser/dist/admin/adminIntegratorSettings.html', '/browser/dist/admin/css/admin.css',
    '/browser/dist//admin/admin.html', '/browser/x/../dist/admin/admin.html', '/browser/dist/%61dmin/admin.html',
] + [f'/browser/{HASH}/admin/{page}.html' for page in (
    'admin', 'adminSettings', 'adminHistory', 'adminAnalytics', 'adminLog', 'adminClusterOverview',
    'adminClusterOverviewAbout', 'ADMIN')] + [
    '/browser/Dist/admin/admin.html', f'/browser/{HASH}/admin%2Fadmin.html',
    '/cool/adminws', '/cool/adminws/', '/cool//adminws', '/cool/?adminws', '/cool/??/adminws',
    '/cool/getMetrics', '/cool/getmetrics', '/cool/?getMetrics',
    '/cool/0x61646d696e7773', '/cool/0x61646D696E7773', '/cool/0x6765744d657472696373',
    '/cool/0x2f61646d696e7773', '/cool/0x3F61646d696e7773', '/cool/0x/adminws', '/cool/0x2f/?adminws',
    '/cool/adminws/../../hosting/discovery', '/cool/adminws/../../browser/dist/cool.html',
    # Leading slashes: nginx merges them for location matching but keeps them in $request_uri and forwards them,
    # and Collabora 26.04.6 and later collapse them; the same in absolute form (any method, HTTP/1.0 too).
    '//cool/adminws', '//cool/getMetrics', '///cool/getMetrics', '//cool//adminws', '//cool/?adminws',
    '////cool/adminws/', '//cool/getmetrics?x=1', '//cool/0x61646d696e7773', '//cool/0x2f/?adminws',
    'http://cloud.example.invalid//cool/adminws', 'http://cloud.example.invalid///cool/getMetrics?x=1',
    'HTTP://cloud.example.invalid//cool//adminws', 'http://cloud.example.invalid/cool/adminws',
    'http://cloud.example.invalid:8000//cool/getMetrics',
    '//collabora-admin/', '//browser/dist/admin/admin.html', f'///browser/{HASH}/admin/adminSettings.html',
    f'http://cloud.example.invalid//browser/{HASH}/admin/admin.html', 'http://cloud.example.invalid//collabora-admin',
]

EDITING_PATHS = [
    '/hosting/discovery', '/hosting/capabilities', '/hosting/wopiAccessCheck',
    f'/browser/{HASH}/cool.html?WOPISrc=https%3A%2F%2Fcloud.example.invalid%2Findex.php%2Fapps%2Frichdocuments%2Fwopi%2Ffiles%2F12_oc',
    f'/browser/{HASH}/bundle.js', f'/browser/{HASH}/admin-bundle.js', f'/browser/{HASH}/l10n/localizations.json',
    f'/browser/{HASH}/admin/adminIntegratorSettings.html', f'/browser/{HASH}/admin/css/admin.css',
    f'/browser/{HASH}/admin/css/adminIntegratorSettings.css', f'/browser/{HASH}/admin/images/Compact.svg',
    '/cool/https%3A%2F%2Fcloud.example.invalid%2Findex.php%2Fapps%2Frichdocuments%2Fwopi%2Ffiles%2F12_oc/ws'
    '?WOPISrc=https%3A%2F%2Fcloud.example.invalid%2Findex.php%2Fapps%2Frichdocuments%2Fwopi%2Ffiles%2F12_oc&compat=/ws',
    '/cool/clipboard?WOPISrc=x&ServerId=1&ViewId=0&Tag=t', '/cool/media?WOPISrc=x&Tag=t',
    'http://cloud.example.invalid/hosting/discovery', f'http://cloud.example.invalid/browser/{HASH}/cool.html',
    # The editor's fallback without websockets (proxy socket): the websocket URL + /<session>/<command>/<serial>,
    # the session a hex string.
    '/cool/https%3A%2F%2Fcloud.example.invalid%2Findex.php%2Fapps%2Frichdocuments%2Fwopi%2Ffiles%2F12_oc/ws'
    '?WOPISrc=https%3A%2F%2Fcloud.example.invalid%2Findex.php%2Fapps%2Frichdocuments%2Fwopi%2Ffiles%2F12_oc'
    '&compat=/ws/0f1e2d3c4b5a6978/write/3',
]

# Collabora decodes cool/0x<hex> wherever it appears in the raw URI, before routing, and drops a token it
# cannot decode; the editor sends that form only with hexify_embedded_urls, which svc-coolwsd keeps off.
# So every Collabora-bound URI containing it answers 404 (in any case), however it is built.
HEX_PATHS = [
    '/cool/0x1/adminws', '/cool/0xabc/getMetrics', '/cool/0xZ/getMetrics', '/cool/0xabc/adminws?x',
    '/browser/dist/cool/0x2e2e2f61646d696e/admin.html', f'/browser/{HASH}/cool/0x2e2e2f61646d696e/adminSettings.html',
    '/browser/dist/cool/0x2e2e2f61646d696e/adminIntegratorSettings.html', '/browser/dist/xcool/0x2e2e2f/admin.html',
    '/cool/0x68747470733a2f2f636c6f75642e6578616d706c652e696e76616c6964/ws?WOPISrc=x&compat=/ws',
    '/cool/0X1/adminws', '/browser/dist/COOL/0x2e2e2f61646d696e/admin.html', '/hosting/discovery/cool/0x1/x',
    '/hosting/capabilities?cool/0x1', '/cool/clipboard?WOPISrc=cool/0x2f&Tag=t', '/remote.php/../cool/0x1/adminws',
    '//cool/0x1/adminws',
]

# Nextcloud's own requests are not proxied to Collabora, so a folder or file whose path contains the same
# letters is served as before.
NEXTCLOUD_LOOKALIKES = [
    ('/remote.php/dav/files/admin/cool/0x1f.txt', ('fastcgi', 'unix:/run/php/php8.4-fpm.sock')),
    ('/remote.php/webdav/School/Cool/0X01%20notes.md', ('fastcgi', 'unix:/run/php/php8.4-fpm.sock')),
    ('/index.php/apps/files/files/12?dir=/cool/0xproject', ('fastcgi', 'unix:/run/php/php8.4-fpm.sock')),
    ('/apps/files/files/12?dir=/cool/0xproject', ('rewrite', '/index.php$request_uri')),
]


class PublicPort(unittest.TestCase):
    def render(self, proto, admin):
        result, calls, files = run_script(RC / 'init-nginx-config/run', env_for(proto, admin),
                                          {'nginx': 'printf "nginx:%s\\n" "$*" >> "$CALL_LOG"'},
                                          ['/run/woow-office', '/run/nginx', '/etc/nginx', '/var/lib/nginx'])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ['nginx:-t'])
        return files

    def configs(self):
        """(label, files) for http and https public URLs, ENABLE_COLLABORA_ADMIN on, off and unset."""
        return [(f'{proto} ENABLE_COLLABORA_ADMIN={admin}', self.render(proto, admin))
                for proto in ('https', 'http') for admin in ('true', 'false', None)]

    def test_no_credentials_are_added_to_any_request(self):
        b64 = base64.b64encode(f'{ADMIN_USER}:{ADMIN_PASS}'.encode()).decode()
        for label, files in self.configs():
            with self.subTest(label):
                self.assertEqual(sorted(files), ['etc/nginx/conf.d/nextcloud-office.conf', 'etc/nginx/nginx.conf'])
                for name, text in files.items():
                    self.assertNotIn('authorization', text.lower(), name)
                    for secret in (ADMIN_USER, ADMIN_PASS, b64):
                        self.assertNotIn(secret, text, name)

    def test_the_script_does_not_read_the_admin_credentials(self):
        text = (RC / 'init-nginx-config/run').read_text()
        for word in ('COLLABORA_ADMIN_USER', 'COLLABORA_ADMIN_PASS', 'Authorization', 'base64'):
            self.assertNotIn(word, text)

    def test_admin_console_answers_404(self):
        for label, files in self.configs():
            block = server(files['etc/nginx/conf.d/nextcloud-office.conf'])
            for path in ADMIN_PATHS:
                with self.subTest(config=label, path=path):
                    self.assertEqual(route(block, path), ('return', '404'))

    def test_editing_is_still_proxied_to_collabora(self):
        for label, files in self.configs():
            block = server(files['etc/nginx/conf.d/nextcloud-office.conf'])
            for path in EDITING_PATHS:
                self.assertEqual(route(block, path), ('proxy', COOLWSD), f'{label}: {path}')

    def test_hex_form_answers_404(self):
        for label, files in self.configs():
            block = server(files['etc/nginx/conf.d/nextcloud-office.conf'])
            for path in HEX_PATHS:
                with self.subTest(config=label, path=path):
                    self.assertEqual(route(block, path), ('return', '404'))

    def test_every_location_that_reaches_collabora_refuses_the_hex_form(self):
        rule = ['if', ['($request_uri', '~*', 'cool/0x', ')'], [['return', ['404'], None]]]
        for label, files in self.configs():
            block = server(files['etc/nginx/conf.d/nextcloud-office.conf'])
            proxied = [loc for loc in locations(block) if ['proxy_pass', [COOLWSD], None] in loc[2]]
            self.assertEqual(sorted(loc[1] for loc in proxied), ['/browser/', '/cool/', '/hosting/'], label)
            for loc in proxied:
                self.assertIn(rule, loc[2], f'{label}: location {loc[1]}')

    def test_nextcloud_paths_with_the_same_letters_are_unchanged(self):
        for label, files in self.configs():
            block = server(files['etc/nginx/conf.d/nextcloud-office.conf'])
            for path, expected in NEXTCLOUD_LOOKALIKES:
                self.assertEqual(route(block, path), expected, f'{label}: {path}')

    def test_nextcloud_is_unchanged(self):
        for label, files in self.configs():
            block = server(files['etc/nginx/conf.d/nextcloud-office.conf'])
            for path in ['/status.php', '/index.php/apps/files/', '/remote.php/dav/files/admin/', '/ocs/v2.php/cloud/user']:
                self.assertEqual(route(block, path), ('fastcgi', 'unix:/run/php/php8.4-fpm.sock'), f'{label}: {path}')
            for path in ['/apps/files/', '/login', '/apps/richdocuments/index']:
                self.assertEqual(route(block, path), ('rewrite', '/index.php$request_uri'), f'{label}: {path}')
            self.assertEqual(route(block, '/healthz'), ('return', '200'), label)
            self.assertEqual(route(block, '/config/config.php'), ('return', '404'), label)

    def test_matcher_follows_nginx_rules(self):
        # The matcher itself: ^~ stops regexes, nested regexes inside ^~ are used, longest prefix wins.
        block = server('server { location ^~ /a/ { location ~ x { return 1; } proxy_pass p; } '
                       'location ~ y { return 2; } location /b/ { return 3; } location ~ /b/z { return 4; } '
                       'location = /c { return 5; } location ^~ /a/long/ { return 6; } }')
        self.assertEqual(route(block, '/a/y'), ('proxy', 'p'))
        self.assertEqual(route(block, '/a/x'), ('return', '1'))
        self.assertEqual(route(block, '/a/long/x'), ('return', '6'))
        self.assertEqual(route(block, '/b/q'), ('return', '3'))
        self.assertEqual(route(block, '/b/z'), ('return', '4'))
        self.assertEqual(route(block, '/b/y'), ('return', '2'))
        self.assertEqual(route(block, '/c'), ('return', '5'))
        self.assertEqual(nginx_uri('/a//b/./c/../d%2Fe?x=/y'), '/a/b/d/e')
        # An `if` inside a location runs before its proxy_pass and sees the raw URI, query included.
        block = server('server { location ^~ /d/ { proxy_pass p; if ($request_uri ~* "x/0x") { return 7; } } }')
        self.assertEqual(route(block, '/d/a'), ('proxy', 'p'))
        self.assertEqual(route(block, '/d/X/0X1'), ('return', '7'))
        self.assertEqual(route(block, '/d/a?b=x/0x'), ('return', '7'))
        self.assertEqual(route(block, '/q/../d/x/0x'), ('return', '7'))
        # Absolute form: only the path and query count, as nginx's $request_uri.
        self.assertEqual(request_uri('http://h//cool/x?y'), '//cool/x?y')
        self.assertEqual(request_uri('HTTPS://h:8000/a'), '/a')
        self.assertEqual(request_uri('//cool/x'), '//cool/x')
        self.assertEqual(route(block, 'http://h//d/x/0x'), ('return', '7'))


class IngressPort(unittest.TestCase):
    def test_ingress_serves_no_admin_console_and_adds_no_credentials(self):
        result, calls, files = run_script(RC / 'init-nextcloud-ingress/run', env_for('https', 'true'),
                                          {'nginx': 'printf "nginx:%s\\n" "$*" >> "$CALL_LOG"'},
                                          ['/run/woow-office', '/etc/nginx'], dirs=['etc/nginx/conf.d'])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ['nginx:-t'])
        text = files['etc/nginx/conf.d/nextcloud-office-ingress.conf']
        self.assertNotIn('authorization', text.lower())
        self.assertNotIn(':9980', text)
        self.assertNotIn(ADMIN_PASS, text)
        block = server(text)
        self.assertIn(['allow', ['172.30.32.2'], None], block)
        self.assertIn(['deny', ['all'], None], block)


class CollaboraLogin(unittest.TestCase):
    def coolconfig(self, admin):
        result, calls, _ = run_script(RC / 'init-collabora-config/run', env_for('https', admin),
                                      {'coolconfig': 'printf "coolconfig %s\\n" "$*" >> "$CALL_LOG"', 'systemctl': ':'},
                                      ['/run'])
        self.assertEqual(result.returncode, 0, result.stderr)
        return [c for c in calls if 'admin_console' in c]

    def password(self, calls):
        values = [c.split(' ', 3)[3] for c in calls if c.startswith('coolconfig set admin_console.password ')]
        self.assertEqual(len(values), 1, calls)
        return values[0]

    def test_on_uses_the_configured_password(self):
        calls = self.coolconfig('true')
        self.assertIn(f'coolconfig set admin_console.username {ADMIN_USER}', calls)
        self.assertEqual(self.password(calls), ADMIN_PASS)

    def test_off_or_unset_sets_a_new_random_password(self):
        for admin in ('false', None, 'yes'):
            first, second = self.password(self.coolconfig(admin)), self.password(self.coolconfig(admin))
            self.assertRegex(first, r'^[0-9a-f]{64}$')
            self.assertNotEqual(first, second)
            self.assertNotEqual(first, ADMIN_PASS)

    def test_the_console_stays_enabled_for_nextclouds_settings_page(self):
        for admin in ('true', 'false'):
            calls = self.coolconfig(admin)
            self.assertFalse([c for c in calls if c.startswith('coolconfig set admin_console.enable ')], calls)
            self.assertIn('coolconfig set admin_console.enable_pam false', calls)

    def argv(self, admin, stub='printf "%s|" "$@" >> "$CALL_LOG"; echo >> "$CALL_LOG"'):
        """(result, each coolconfig call's arguments as a list): empty arguments stay visible."""
        result, calls, _ = run_script(RC / 'init-collabora-config/run', env_for('https', admin),
                                      {'coolconfig': stub, 'systemctl': ':'}, ['/run'])
        return result, [c.split('|')[:-1] for c in calls]

    def test_off_or_unset_leaves_no_admin_username(self):
        # Collabora refuses every admin login when the username is empty, before it checks any password,
        # including a hashed secure_password left in coolwsd.xml.
        for admin in ('false', None, 'yes'):
            result, calls = self.argv(admin)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([c for c in calls if c[1] == 'admin_console.username'],
                             [['set', 'admin_console.username', '']], admin)
            self.assertNotIn(ADMIN_USER, sum(calls, []), admin)
            self.assertNotIn(ADMIN_PASS, sum(calls, []), admin)
        result, calls = self.argv('true')
        self.assertEqual([c for c in calls if c[1] == 'admin_console.username'],
                         [['set', 'admin_console.username', ADMIN_USER]])

    def test_no_admin_password_reaches_the_log(self):
        # The real coolconfig prints the previous and the new value of every `set` to stdout, which s6
        # sends to the add-on log: up to 0.2.12 COLLABORA_ADMIN_PASS was in the docker log after every
        # start (stg 2026-12-24, fix list M-9). The stub prints like coolconfig does.
        stub = ('printf "%s|" "$@" >> "$CALL_LOG"; echo >> "$CALL_LOG"; '
                'echo "Previous value found in config file: \\"\\""; echo "Changing value to: \\"$3\\""')
        for admin in ('true', 'false', None):
            result, calls = self.argv(admin, stub)
            self.assertEqual(result.returncode, 0, result.stderr)
            passwords = [c[2] for c in calls if c[1] == 'admin_console.password']
            self.assertEqual(len(passwords), 1, calls)
            self.assertTrue(passwords[0])
            for stream in (result.stdout, result.stderr):
                self.assertNotIn(passwords[0], stream, admin)
                self.assertNotIn(ADMIN_PASS, stream, admin)
            # Other settings keep coolconfig's output: it is how a wrong value is found in the log.
            self.assertIn('Changing value to', result.stdout, admin)

    def test_a_failed_admin_setting_stops_the_script(self):
        # Without `|| true`: s6 then does not start coolwsd (it depends on this script), instead of
        # running with whatever login an earlier start left in coolwsd.xml.
        for key in ('admin_console.username', 'admin_console.password', 'admin_console.enable_pam'):
            stub = f'printf "%s|" "$@" >> "$CALL_LOG"; echo >> "$CALL_LOG"; [ "$2" != {key} ] || exit 1'
            for admin in ('true', 'false'):
                result, calls = self.argv(admin, stub)
                self.assertNotEqual(result.returncode, 0, f'{key} {admin}')
                self.assertEqual(calls[-1][1], key, f'{key} {admin}: stops at the failed setting')

    def coolwsd_args(self, admin):
        result, calls, _ = run_script(RC / 'svc-coolwsd/run', env_for('https', admin),
                                      {'woow-coolwsd-run': 'for a in "$@"; do printf "arg:%s\\n" "$a" >> "$CALL_LOG"; done',
                                       'chown': ':'},
                                      ['/run', '/data', '/var/cache'])
        self.assertEqual(result.returncode, 0, result.stderr)
        return [c[4:] for c in calls if c.startswith('arg:')]

    def test_coolwsd_command_line_settles_the_login(self):
        # --o: settings outrank coolwsd.xml, so a leftover username, password or PAM setting there cannot
        # turn the login back on.
        for admin in ('false', None, 'yes'):
            args = self.coolwsd_args(admin)
            self.assertIn('--o:admin_console.username=', args, admin)
            self.assertIn('--o:admin_console.enable_pam=false', args, admin)
        args = self.coolwsd_args('true')
        self.assertFalse([a for a in args if a.startswith('--o:admin_console.username')], args)
        self.assertIn('--o:admin_console.enable_pam=false', args)
        self.assertFalse([a for a in args if 'password' in a or ADMIN_PASS in a or ADMIN_USER in a], args)

    def test_coolwsd_keeps_hex_urls_off(self):
        # The public port refuses cool/0x<hex> URIs; the editor uses them only with hexify_embedded_urls.
        for admin in ('true', 'false'):
            self.assertIn('--o:hexify_embedded_urls=false', self.coolwsd_args(admin))


if __name__ == '__main__':
    unittest.main()
