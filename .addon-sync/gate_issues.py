#!/usr/bin/env python3
"""Upgrade gate issues of a Mirror source (release-gating #287, parent ADR-0006).

A Mirror source has no PR, so its upgrade comparison (sha mode, #167) leaves no record but the mirror-sync run. After
each mirror-sync run, `woow-addon-gate-issues.yml` runs this with the run's verdicts (the upgrade comparison's output
`verdicts`) in the source repository itself, with that repository's own GITHUB_TOKEN (issues: write) and no other
credential: one issue per add-on version that failed or is held (暫緩), labelled LABEL, found again by the marker in its
body. Each run:
  - an open issue closes when the add-on has a stable Release of its version or a newer one (its tag rule, addon_sync),
    or, held, when the run's verdict for the add-on is no longer held at that version (the hold is lifted);
  - an add-on that failed or is held at version V gets its issue for V: opened, reopened when closed, updated with a
    comment when it changes between failed and held, and left alone when it is the same (no duplicate, no comment);
    not when a stable Release of V or newer exists (a downgrade fails the comparison, but such an issue would close
    at once).
Without verdicts (the comparison did not run or ended before its verdicts) only the Release rule closes issues.
The private version_control repository keeps its own linked record, written from .170 (rebuild_schedule.py tick),
never from here: no public repository holds a credential that can write a private one.
"""
from __future__ import annotations
import argparse, json, os, re, sys
from addon_sync import (Blocked, GitHub, all_releases, config_version, find_provider, latest_release, locate,
    publishes_releases, release_tag, stable_versions, version_cmp, workflow_command)

LABEL='upgrade-gate'
# A version goes into an issue title and body; upstream writes it, so only a plain version string is used.
SAFE_VERSION=re.compile(r'[0-9A-Za-z][0-9A-Za-z.+_~-]{0,63}')
FAILED,HELD='failed','held'

def marker(cid, version, kind):return f'<!-- upgrade-gate:{json.dumps({"id":cid,"version":version,"kind":kind},sort_keys=True)} -->'
MARKER=re.compile(r'<!-- upgrade-gate:(\{.*?\}) -->')

def title(cid, version, kind):
    return f'Upgrade comparison failed: {cid} {version}' if kind==FAILED else f'Held (暫緩): {cid} {version}'

HELD_WHY={'core':'its Core requirement (config.yaml `homeassistant:`) is above the shipping Core version (Store `.addon-sync/shipping-core.json`)',
    'ceiling':'its version is above the version ceiling in the overlay (`.mirror/<add-on dir>/version-ceiling.yaml`)'}

def body(cid, version, kind, verdict, sha, run_url, latest_tag):
    lines=[marker(cid,version,kind),'']
    if kind==FAILED:
        lines.append(f'The upgrade comparison (sha mode) of **{cid}** version `{version}` failed, so it gets no Release and the Store does not ship it.')
        lines.append(f'Failed in: {", ".join(verdict.get("failed_in") or ["(not given)"])}. The run summary gives the reasons.')
    else:
        lines.append(f'**{cid}** version `{version}` is held (暫緩): {HELD_WHY.get(verdict.get("held_by"),"held")}. It gets no Release until the hold is lifted; the other add-ons are not held.')
    lines+=['',f'- Commit: `{sha}`',f'- Run: {run_url}',f'- Latest stable Release: {latest_tag or "none"}','',
        f'Closed automatically when the add-on has a stable Release of `{version}` or newer'+(', or when a later run no longer holds this version.' if kind==HELD else '.'),
        'Opened by mirror-sync (Store `woow-addon-gate-issues.yml`, release-gating #287).']
    return '\n'.join(lines)

def gate_issues(gh, repo):
    """Every issue (open or closed) of repo with LABEL and a readable marker, as (issue, {id, version, kind})."""
    out=[];page=1
    while True:
        batch=gh.api(repo,f'issues?state=all&labels={LABEL}&per_page=100&page={page}')
        for issue in batch:
            if 'pull_request' in issue:continue
            m=MARKER.search(issue.get('body') or '')
            if not m:continue
            try:key=json.loads(m[1])
            except ValueError:continue
            if isinstance(key,dict) and {'id','version','kind'}<=key.keys():out.append((issue,key))
        if len(batch)<100:return out
        page+=1

def released_at_or_above(provider, comp, releases, version):
    """(tag, version) of the add-on's latest stable Release when it is `version` or newer, else None (also when the two
    cannot be ordered: the issue stays open for a person)."""
    latest=latest_release(stable_versions(provider,comp,releases))
    if latest is None:return None
    try:newer=version_cmp(latest,version)>=0
    except ValueError:return None
    return (release_tag(provider,comp,latest),latest) if newer else None

def sync(gh, registry, repo, sha, verdicts, run_url, dry_run=False):
    """Open, reopen, update or close the gate issues of repo for one mirror-sync run (module docstring). `verdicts` is the
    upgrade comparison's list of {id, verdict, held_by?, failed_in?}, or None when there are none. Returns the actions as
    (action, add-on id, version, issue number or None); `dry_run` returns them without writing. ValueError for a version
    that is not a plain version string (upstream writes it; it would go into the issue)."""
    provider=find_provider(registry,repo)
    comps={c['id']:c for c in provider['components'] if publishes_releases(c)}
    releases=all_releases(gh,repo)
    def write(path,data,method):
        if not dry_run:return gh.api(repo,path,data,method)
    def comment(issue,text):write(f'issues/{issue["number"]}/comments',{'body':text},'POST')
    # This run's verdict and version of each add-on it judged: {id: (verdict, version, verdict object)}.
    current={}
    for v in verdicts or []:
        cid=v.get('id') if isinstance(v,dict) else None
        if cid not in comps:continue
        _,raw=locate(gh,repo,comps[cid],sha);version=config_version(raw)
        if version is None or not SAFE_VERSION.fullmatch(version):raise ValueError(f'{cid}: version {version!r} at {sha} is not a plain version string')
        current[cid]=(v.get('verdict'),version,v)
    actions=[];existing=gate_issues(gh,repo)
    def close(issue,key,text):
        actions.append(('close',key['id'],key['version'],issue['number']))
        comment(issue,text);write(f'issues/{issue["number"]}',{'state':'closed','state_reason':'completed'},'PATCH')
        issue['state']='closed'
    for issue,key in existing:
        if issue.get('state')!='open' or key['id'] not in comps:continue
        tag=released_at_or_above(provider,comps[key['id']],releases,key['version'])
        if tag:close(issue,key,f'Release {tag[0]} (version {tag[1]}, not lower than {key["version"]}) exists. Closing.');continue
        if key['kind']!=HELD or key['id'] not in current:continue
        verdict,version,_=current[key['id']]
        # Held at this version still, or failed at it (the issue is updated below): not lifted.
        if version==key['version'] and verdict in (HELD,FAILED):continue
        close(issue,key,f'The hold is lifted: this run ({run_url}) gives {key["id"]} {version} the verdict {verdict}. Closing.')
    for cid,(kind,version,v) in current.items():
        if kind not in (FAILED,HELD):continue
        comp=comps[cid]
        # A stable Release of this version or newer would close the issue at once (a downgrade fails the comparison).
        if released_at_or_above(provider,comp,releases,version):continue
        latest=latest_release(stable_versions(provider,comp,releases))
        fields={'title':title(cid,version,kind),'body':body(cid,version,kind,v,sha,run_url,latest and release_tag(provider,comp,latest))}
        found=next(((i,k) for i,k in existing if k['id']==cid and k['version']==version),None)
        if found is None:
            actions.append(('open',cid,version,None))
            try:write('labels',{'name':LABEL,'color':'d93f0b','description':'Upgrade comparison failed or held (release-gating #287)'},'POST')
            except Blocked as e:
                if 'HTTP 422' not in str(e):raise  # 422: the label exists
            write('issues',{**fields,'labels':[LABEL]},'POST')
        elif found[0].get('state')!='open':
            actions.append(('reopen',cid,version,found[0]['number']))
            write(f'issues/{found[0]["number"]}',{**fields,'state':'open'},'PATCH');comment(found[0],f'{"Failed" if kind==FAILED else "Held (暫緩)"} again in {run_url}. Reopened.')
        elif found[1]['kind']!=kind:
            actions.append(('update',cid,version,found[0]['number']))
            write(f'issues/{found[0]["number"]}',fields,'PATCH');comment(found[0],f'Now {"failed" if kind==FAILED else "held (暫緩)"} in {run_url}.')
        else:actions.append(('unchanged',cid,version,found[0]['number']))
    return actions

def main(argv=None, gh=None):
    p=argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('--registry',default='.addon-sync/registry.json');p.add_argument('--repo',default=os.environ.get('GITHUB_REPOSITORY'))
    p.add_argument('--sha',required=True);p.add_argument('--run-url',required=True)
    p.add_argument('--verdicts',default='',help="the upgrade comparison's output verdicts (JSON array); '' when it gave none: only Releases close issues")
    p.add_argument('--dry-run',action='store_true')
    a=p.parse_args(argv)
    try:
        verdicts=json.loads(a.verdicts) if a.verdicts.strip() else None
        if verdicts is not None and not isinstance(verdicts,list):raise ValueError('verdicts must be a JSON array')
        registry=json.loads(open(a.registry,encoding='utf-8').read())
        for action,cid,version,number in sync(gh or GitHub(),registry,a.repo,a.sha,verdicts,a.run_url,a.dry_run):
            print(('would ' if a.dry_run else '')+f'{action} issue for {cid} {version}'+(f' (#{number})' if number else ''))
    except (ValueError,KeyError,TypeError,OSError,Blocked) as e:
        print(workflow_command('error','Upgrade gate issues',str(e)));return 1
    return 0

if __name__=='__main__':sys.exit(main())
