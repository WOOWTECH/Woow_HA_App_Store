#!/usr/bin/env python3
"""Fail fast when the workflow's GITHUB_TOKEN cannot write the target GHCR package.

image-publish.yml builds and verifies a multi-gigabyte image for about ten minutes before it pushes. On 2026-12-08
both amd64 attempts were refused at that last step ("denied: permission_denied: write_package"): the amd64 package
was first pushed by hand, is not linked to this repository, and so the workflow's token has no write access to it.
This asks GHCR the same question first, in seconds. It exchanges the token for a registry token with push scope and
starts a blob upload (POST /v2/<name>/blobs/uploads/, the first request of every docker push), then leaves that upload
alone: GHCR does not support cancelling one (a live run on 2026-12-15 got HTTP 405 for the cancel request), and a
session that never receives data expires by itself. It never sends data, never completes an upload and never writes a
manifest, so nothing is published and no package version appears (the package's version list was identical before and
after that live run).

  outcome                    --mode publish          --mode dry-run
  writable (2xx)             exit 0                  exit 0
  denied (HTTP 401 or 403)   exit 1, explanation     exit 0, warning: a publish would stop here
  inconclusive               exit 0, warning         exit 0, warning
  bad arguments or no token  exit 2                  exit 2

"Inconclusive" (no answer, 5xx, a status this script does not know) never stops a publish: the publish step itself
stays the authority, and a probe that misjudged an unusual answer must not become a new reason for a release to fail.

The token is read from GITHUB_TOKEN, sent only to the registry host's token endpoint and never printed; the registry
token it is exchanged for is masked in the Actions log as well, and goes only to the upload endpoint. Redirects are
not followed, so a credential cannot be handed to another host. Python standard library only.
"""
import argparse
import base64
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

REGISTRY = 'https://ghcr.io'
ATTEMPTS = 3          # per request, only for "no answer", 5xx and 429
RETRY_DELAY = 2.0     # seconds between attempts
TIMEOUT = 20          # seconds per request
MAX_BODY = 65536
IMAGE = re.compile(r'ghcr\.io/([a-z0-9][a-z0-9._-]*)/([a-z0-9][a-z0-9._-]*(?:/[a-z0-9][a-z0-9._-]*)*)')
UNSAFE = re.compile(r'[^\x20-\x7e]')
TOKEN = re.compile(r'[\x21-\x7e]+')   # one word: it is printed once, as an ::add-mask:: line
AGENT = 'woowtechbot-ghcr-write-check'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def mask(text, secrets):
    """The text with every known secret replaced; used for everything this script prints."""
    text = str(text)
    for secret in secrets:
        if secret:
            text = text.replace(secret, '***')
    return text


def clean(text, secrets=(), limit=300):
    """Text from the network, safe to print: secrets masked, control characters and non-ASCII replaced, bounded."""
    return UNSAFE.sub('?', mask(text, secrets))[:limit]


def registry_error(body):
    """(code, message) of the first entry of a registry error document, or ('', '')."""
    try:
        first = json.loads(body)['errors'][0]
        return str(first.get('code', '')), str(first.get('message', ''))
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return '', ''


def call(method, url, headers):
    """One HTTP request, retried only when nobody answered or the answer was 5xx/429. (status, headers, body);
    status is None when there was no answer."""
    request = urllib.request.Request(url, method=method, headers=headers, data=b'' if method == 'POST' else None)
    last = (None, {}, b'')
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with OPENER.open(request, timeout=TIMEOUT) as response:
                return response.status, response.headers, response.read(MAX_BODY)
        except urllib.error.HTTPError as error:
            try:
                body = error.read(MAX_BODY)
            except OSError:
                body = b''
            last = (error.code, error.headers, body)
            error.close()
            if error.code < 500 and error.code != 429:
                return last
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
            last = (None, {}, b'')
        if attempt < ATTEMPTS:
            time.sleep(RETRY_DELAY)
    return last


def probe(base, repository_path, actor, token, learn_secret):
    """Ask the registry whether this token may start an upload for the repository.

    Returns a dict: outcome ('writable', 'denied' or 'inconclusive'), step (which request decided it), status (HTTP
    status or None) and body (the answer, for a refusal). learn_secret receives the registry token as soon as there
    is one, so the caller can mask it.
    """
    basic = base64.b64encode(f'{actor}:{token}'.encode()).decode()
    scope = urllib.parse.quote(f'repository:{repository_path}:push,pull', safe='')
    status, _, body = call('GET', f'{base}/token?service=ghcr.io&scope={scope}',
                           {'Authorization': f'Basic {basic}', 'User-Agent': AGENT})
    result = {'step': 'token request', 'status': status, 'body': body}
    if status in (401, 403):
        return {**result, 'outcome': 'denied'}
    try:
        answer = json.loads(body) if status == 200 else {}
        registry_token = answer.get('token') or answer.get('access_token')
    except (ValueError, AttributeError):
        registry_token = None
    if not isinstance(registry_token, str) or not TOKEN.fullmatch(registry_token):
        return {**result, 'outcome': 'inconclusive'}
    learn_secret(registry_token)

    bearer = {'Authorization': f'Bearer {registry_token}', 'User-Agent': AGENT}
    status, _, body = call('POST', f'{base}/v2/{repository_path}/blobs/uploads/', bearer)
    result = {'step': 'upload request', 'status': status, 'body': body}
    if status in (401, 403):
        return {**result, 'outcome': 'denied'}
    if status is None or not 200 <= status < 300:
        return {**result, 'outcome': 'inconclusive'}
    return {**result, 'outcome': 'writable'}


def settings_urls(owner, package, owner_type):
    name = urllib.parse.quote(package, safe='')
    users = f'https://github.com/users/{owner}/packages/container/{name}/settings'
    orgs = f'https://github.com/orgs/{owner}/packages/container/{name}/settings'
    kind = (owner_type or '').strip().lower()
    return [orgs] if kind == 'organization' else [users] if kind == 'user' else [users, orgs]


def explanation(image, owner, package, detail, repository, owner_type, publish):
    """What to tell the person who started the run, Traditional Chinese first and English after it."""
    urls = settings_urls(owner, package, owner_type)
    where = repository or 'this repository'
    zh = [
        'GHCR 寫入權限檢查沒有通過' + ('，已在建置之前停止（不必等 10 多分鐘的建置才發現）。' if publish else
                                       '。這次是乾跑，會繼續建置與驗證；但正式發布（confirm=PUBLISH）會在這裡停下。'),
        f'  映像：{image}',
        f'  GHCR 的回答：{detail}',
        '  原因：這個工作流程的 GITHUB_TOKEN 不能寫入這個套件。最常見的是套件不是由本倉庫的工作流程第一次推上去的'
        '（例如人工推送），所以沒有連到本倉庫。',
        '  修正（只有套件擁有者能做，GitHub 沒有提供 API）：',
        f'    1. 開啟套件設定頁：{urls[0]}' + (f'（若擁有者是組織：{urls[1]}）' if len(urls) > 1 else ''),
        f'    2. 在「Manage Actions access」按「Add Repository」，選 {where}，角色選「Write」。',
        '    3. 回到 Actions 重新執行這個流程。',
        '  若套件設定已經加過這個倉庫，再確認這個工作的 permissions 有 packages: write。',
    ]
    en = [
        'GHCR write check failed' + ('; stopped before the build (no need to wait ten minutes for the push to be '
                                     'refused).' if publish else '. This is a dry run, so the build and verification '
                                     'continue; a real publish (confirm=PUBLISH) would stop here.'),
        f'  Image: {image}',
        f'  GHCR answered: {detail}',
        "  Cause: this workflow's GITHUB_TOKEN may not write the package. The usual reason is that the package was not "
        'first pushed by a workflow of this repository (for example it was pushed by hand), so it is not linked to it.',
        '  Fix (only the package owner can do it; GitHub has no API for it):',
        f'    1. Open the package settings: {urls[0]}' + (f' (if the owner is an organization: {urls[1]})'
                                                          if len(urls) > 1 else ''),
        f'    2. Under "Manage Actions access" choose "Add Repository", select {where} and give it the role "Write".',
        '    3. Re-run this workflow.',
        '  If this repository is already added there, also check that the job has permissions: packages: write.',
    ]
    return zh + [''] + en


def main(argv=None, env=None, out=None):
    env = os.environ if env is None else env
    out = sys.stdout if out is None else out
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--image', required=True,
                        help='target image repository in lower case, e.g. ghcr.io/woowtech/amd64-woowtechbot')
    parser.add_argument('--mode', choices=('publish', 'dry-run'), required=True,
                        help='publish: a refusal stops the run; dry-run: a refusal is only a warning')
    parser.add_argument('--owner-type', default='', help='User or Organization (picks the package settings URL)')
    parser.add_argument('--registry-url', default=REGISTRY, help=argparse.SUPPRESS)
    try:
        args = parser.parse_args(argv)
    except SystemExit as error:
        return 2 if error.code else 0

    token = env.get('GITHUB_TOKEN', '')
    actor = env.get('GITHUB_ACTOR') or 'github-actions'
    secrets = [token, base64.b64encode(f'{actor}:{token}'.encode()).decode()]
    publish = args.mode == 'publish'

    if hasattr(out, 'reconfigure'):
        out.reconfigure(errors='backslashreplace')   # a C locale must not turn the Chinese text into a crash

    def say(text=''):
        print(mask(text, secrets), file=out, flush=True)

    def annotate(level, title, text):
        say(f'::{level} title={title}::' + mask(text, secrets).replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A'))

    def summarize(title, items):
        path = env.get('GITHUB_STEP_SUMMARY')
        if path:
            try:
                with open(path, 'a', encoding='utf-8') as handle:
                    handle.write(f'### {title}\n\n' + ''.join(f'- {mask(item, secrets)}\n' for item in items) + '\n')
            except OSError:
                pass

    match = IMAGE.fullmatch(args.image)
    registry = urllib.parse.urlsplit(args.registry_url)
    allowed = (registry.scheme == 'https' and registry.hostname == 'ghcr.io') or (
        registry.scheme == 'http' and registry.hostname in ('127.0.0.1', 'localhost'))
    problem = ('GITHUB_TOKEN is not set' if match and allowed and not token else
               'the image must look like ghcr.io/<owner>/<name> in lower case' if not match else
               'the registry must be https://ghcr.io' if not allowed else '')
    if problem:
        say(f'GHCR write check cannot run: {problem}. / GHCR 寫入權限檢查無法執行。')
        summarize('GHCR write check could not run', [problem])
        return 2
    owner, package = match.groups()

    def learn_secret(value):
        secrets.append(value)
        if env.get('GITHUB_ACTIONS') == 'true':
            print(f'::add-mask::{value}', file=out, flush=True)

    result = probe(args.registry_url.rstrip('/'), f'{owner}/{package}', actor, token, learn_secret)
    step, status = result['step'], result['status']
    answered = 'no answer' if status is None else f'HTTP {status}'

    if result['outcome'] == 'writable':
        say(f"GHCR write check passed: {args.image} accepts an upload from this workflow's token ({step}: {answered}); "
            'the unused upload is left to expire; nothing was published. / GHCR 寫入權限檢查通過：'
            f'{args.image} 接受這個工作流程的 token 開始上傳；沒有送出任何資料，這個上傳會自己過期，沒有發布任何東西。')
        summarize('GHCR write check: passed', [f'image: `{args.image}`', f'{step}: {answered}',
                                               'the unused upload is left to expire', 'nothing was published'])
        return 0

    if result['outcome'] == 'inconclusive':
        say(f'GHCR write check inconclusive ({step}: {answered}); continuing. The publish step reports the real result. '
            f'/ GHCR 寫入權限檢查無法確定（{step}：{answered}）；繼續執行，實際結果以推送步驟為準。')
        annotate('warning', 'GHCR write check inconclusive',
                 f'{step}: {answered}. Continuing; the publish step reports the real result.')
        summarize('GHCR write check: inconclusive', [f'image: `{args.image}`', f'{step}: {answered}'])
        return 0

    code, message = (clean(item, secrets, 200) for item in registry_error(result['body']))
    detail = f'{step}: {answered}' + (f' {code}' if code else '') + (f' - {message}' if message else '')
    for line in explanation(args.image, env.get('GITHUB_REPOSITORY_OWNER') or owner, package, detail,
                            env.get('GITHUB_REPOSITORY', ''), args.owner_type, publish):
        say(line)
    repository = env.get('GITHUB_REPOSITORY') or 'this repository'
    annotate('error' if publish else 'warning', 'GHCR write check failed' if publish else 'GHCR write check would fail a publish',
             f'GITHUB_TOKEN 不能寫入 {args.image}（{step}：{answered}）。請套件擁有者在套件設定頁的 Manage Actions access '
             f'加入 {repository} 並給 Write。 / The workflow token cannot write {args.image} ({step}: {answered}). '
             f'The package owner must add {repository} with the role Write under Manage Actions access in the package '
             'settings.')
    summarize('GHCR write check: DENIED' + ('' if publish else ' (dry run, advisory: a publish would stop here)'),
              [f'image: `{args.image}`', f'{step}: {answered}', 'fix: see the log of this step'])
    return 1 if publish else 0


if __name__ == '__main__':
    sys.exit(main())
