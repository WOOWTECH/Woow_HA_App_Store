import contextlib,io,json,os,pathlib,subprocess,tarfile,tempfile,unittest
from unittest.mock import patch
import addon_sync as s
import download_addon as d
import rebrand_sync as mirror

def archive(items=None,kind=None):
    b=io.BytesIO()
    with tarfile.open(fileobj=b,mode='w:gz') as t:
        for name,body in (items or {'repo/pkg/config.yaml':b'name: Test\nslug: test\nversion: 1.0.0\narch: [amd64]\nimage: ghcr.io/example/test\nboot: auto\n'}).items():
            m=tarfile.TarInfo(name);m.size=len(body);m.mode=0o755
            if kind:m.type=kind;m.linkname='/outside'
            t.addfile(m,io.BytesIO(body))
    return b.getvalue()

def entry(raw):
    files=s.context_files(raw,'pkg');cfg=s.config_from_files(files,'config.yaml')
    return {'id':'test','name':'Test','repository':'WOOWTECH/test','source_sha':'a'*40,'source_path':'pkg','config_file':'config.yaml','config_sha256':s.digest(files['config.yaml'][0]),'config':cfg,'archive_sha256':s.digest(raw),'architectures':['amd64'],'images':{'amd64':{'reference':'ghcr.io/example/test:1.0.0','digest':'sha256:'+'a'*64}},'version':'1.0.0','channel':'stable','context_fingerprint':'fp','publisher_run_id':'123'}

def ships_without_required_workflows(provider):
    """Release-gating #103: an exempt provider that ships (an enabled component) has no branch rules, so its
    required_workflows are the only check before the Store takes a commit; they must not be empty. Mirrors are the
    exception: a mirror-sync run belongs to the commit before its push, so they rely on the published-image check
    and pipeline #91's comparison before each Release."""
    exempt=provider['branch_rules'].get('exempt')
    if exempt is None or exempt.startswith('mirror:'):return False
    if not any(c.get('enabled',True) for c in provider['components']):return False
    return not provider['required_workflows']

class Tests(unittest.TestCase):
    def test_readme_versions_follow_catalog_preserving_editorial_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);readme=root/'README.md'
            readme.write_text('# Store\n\n| `woow_ha_pi_agent` | Pi Agent | 0.14.5 | 預建映像 | 說明 |\n| `unregistered` | Keep | 1.0 | build | note |\n\nOther text\n',encoding='utf-8')
            catalog={'components':{'woow_ha_pi_agent':{'version':'0.15.0'}}}
            self.assertTrue(s.sync_readme_versions(root,catalog))
            self.assertIn('| Pi Agent | 0.15.0 | 預建映像 | 說明 |',readme.read_text(encoding='utf-8'))
            self.assertIn('| `unregistered` | Keep | 1.0 | build | note |',readme.read_text(encoding='utf-8'))
            self.assertTrue(readme.read_text(encoding='utf-8').endswith('Other text\n'))
            self.assertFalse(s.sync_readme_versions(root,catalog))
    def test_readme_range_rows_follow_catalog_preserving_editorial_content(self):
        # #194: rows such as `woow_ha_core_1..5` stand for five catalog components.
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);readme=root/'README.md'
            rows=['| `woow_ha_core_1..5` | Woowtech HA Core 1-5 | 2.3.0 | 本機建置 | 巢狀 HA Core（port 8124-8128） |',
                  '| `apporo_ha_core_1..3` | Apporo HA Core 1-3 | 2.3.0 | 本機建置 | **與同編號的 `woow_ha_core_N` 相同 port** |',
                  '| `partial_1..3` | Partial | 0.9 | build | only 2 is in the catalog |',
                  '| `absent_1..2` | Absent | 0.1 | build | keep |',
                  '| `reversed_5..1` | Reversed | 0.2 | build | keep |']
            readme.write_text('# Store\n\n'+'\n'.join(rows)+'\n\nOther text\n',encoding='utf-8')
            catalog={'components':{**{f'woow_ha_core_{n}':{'version':'2.4.4'} for n in range(1,6)},
                                   'apporo_ha_core_1':{'version':'2.4.4'},'apporo_ha_core_2':{'version':'2.5.0'},'apporo_ha_core_3':{'version':'2.4.4'},
                                   'partial_2':{'version':'1.0'},'reversed_1':{'version':'9.9'},'reversed_5':{'version':'9.9'}}}
            self.assertTrue(s.sync_readme_versions(root,catalog))
            text=readme.read_text(encoding='utf-8')
            self.assertIn('| `woow_ha_core_1..5` | Woowtech HA Core 1-5 | 2.4.4 | 本機建置 | 巢狀 HA Core（port 8124-8128） |\n',text)
            # Members on different versions are all shown, in member order, without repeats.
            self.assertIn('| `apporo_ha_core_1..3` | Apporo HA Core 1-3 | 2.4.4 / 2.5.0 | 本機建置 | **與同編號的 `woow_ha_core_N` 相同 port** |\n',text)
            self.assertIn('| `partial_1..3` | Partial | 1.0 | build | only 2 is in the catalog |\n',text)
            self.assertIn(rows[3]+'\n',text);self.assertIn(rows[4]+'\n',text)
            self.assertTrue(text.endswith('Other text\n'))
            self.assertFalse(s.sync_readme_versions(root,catalog))
    def test_readme_range_row_does_not_swallow_a_single_slug(self):
        self.assertEqual(s.readme_row_members('woow_ha_core_1'),['woow_ha_core_1'])
        self.assertEqual(s.readme_row_members('woow_ha_core_1..3'),['woow_ha_core_1','woow_ha_core_2','woow_ha_core_3'])
        self.assertEqual(s.readme_row_members('core10..11'),['core10','core11'])
    def test_store_readme_sync_changes_only_version_cells(self):
        # The real Store README and catalog: every row the sync rewrites keeps all cells but the version,
        # and the HA Core range rows show their components' catalog versions.
        here=pathlib.Path(__file__).resolve().parent
        catalog=json.loads((here/'catalog.json').read_text(encoding='utf-8'))
        before=(here.parent/'README.md').read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);(root/'README.md').write_text(before,encoding='utf-8')
            s.sync_readme_versions(root,catalog)
            after=(root/'README.md').read_text(encoding='utf-8')
        old,new=before.split('\n'),after.split('\n');self.assertEqual(len(old),len(new))
        for a,b in zip(old,new):
            if a!=b:
                ca,cb=a.split(' | '),b.split(' | ');self.assertEqual(len(ca),len(cb),b)
                self.assertEqual(ca[:2]+ca[3:],cb[:2]+cb[3:],b)
        for base in ('woow_ha_core_','apporo_ha_core_'):
            row=next(l for l in new if l.startswith(f'| `{base}1..5` |'))
            expected=list(dict.fromkeys(str(catalog['components'][f'{base}{n}']['version']) for n in range(1,6)))
            self.assertEqual(row.split(' | ')[2],' / '.join(expected),row)
    def test_readme_versions_reject_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);other=root/'other';other.write_text('keep')
            (root/'README.md').symlink_to(other)
            with self.assertRaises(s.Blocked):s.sync_readme_versions(root,{'components':{}})
            self.assertEqual(other.read_text(),'keep')
    def test_consume_unchanged_catalog_repairs_stale_readme(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);(root/'.addon-sync').mkdir()
            (root/'.addon-sync/catalog.json').write_text(json.dumps({'schema':1,'components':{'test':{'version':'1.2.0'}}}))
            (root/'README.md').write_text('| `test` | Test | 1.0.0 | build | note |\n',encoding='utf-8')
            report,catalog=s.consume(None,{'providers':{}},root)
            self.assertEqual(report,[]);self.assertIn('| 1.2.0 |',(root/'README.md').read_text(encoding='utf-8'))
    def test_consume_reports_blocked_readme_without_failing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);(root/'.addon-sync').mkdir();other=root/'other';other.write_text('keep')
            (root/'.addon-sync/catalog.json').write_text(json.dumps({'schema':1,'components':{'test':{'version':'1.2.0'}}}))
            (root/'README.md').symlink_to(other)
            report,catalog=s.consume(None,{'providers':{}},root)
            self.assertEqual(report,[{'id':'README.md','state':'blocked','reason':'README is a symlink'}])
            self.assertIn('catalog_id',json.loads((root/'.addon-sync/catalog.json').read_text()));self.assertEqual(other.read_text(),'keep')
    def test_rebrand_only_download_resources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);store=root/'store';target=root/'private';(store/'.addon-sync').mkdir(parents=True);target.mkdir()
            (target/'README.md').write_text('private original')
            catalog={'schema':1,'components':{},'catalog_id':s.digest(s.canonical({}))}
            (store/'.addon-sync/catalog.json').write_text(json.dumps(catalog));(store/'.addon-sync/download_addon.py').write_text('# public downloader\n')
            state=mirror.render(store,target,'a'*40)
            self.assertEqual((target/'README.md').read_text(),'private original');self.assertEqual(state['component_count'],0)
            self.assertEqual({p.name for p in (target/'release/addons').iterdir()},{'catalog.json','download_addon.py','README.md','sync-state.json'})
    def test_rebrand_rejects_bad_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);(root/'.addon-sync').mkdir();(root/'.addon-sync/catalog.json').write_text(json.dumps({'schema':1,'components':{},'catalog_id':'wrong'}))
            with self.assertRaises(ValueError):mirror.render(root,root/'private','a'*40)
    def test_rebrand_rejects_symlink_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);(root/'.addon-sync').mkdir();(root/'.addon-sync/catalog.json').write_text(json.dumps({'schema':1,'components':{},'catalog_id':s.digest(s.canonical({}))}))
            (root/'outside').mkdir();(root/'private').mkdir();(root/'private/release').symlink_to(root/'outside')
            with self.assertRaises(ValueError):mirror.render(root,root/'private','a'*40)
    def test_root_api_has_no_trailing_slash(self):
        class Response(io.BytesIO):
            def __enter__(self):return self
            def __exit__(self,*args):pass
        with patch.object(s.urllib.request,'urlopen',return_value=Response(b'{}')) as request:
            s.GitHub('').api('WOOWTECH/test','')
            self.assertEqual(request.call_args[0][0].full_url,'https://api.github.com/repos/WOOWTECH/test')
    def test_source_copy_present(self):
        self.assertTrue(s.source_build_supported({'Dockerfile':(b'FROM test\nCOPY rootfs /\n',0o644),'rootfs/etc/file':(b'x',0o644)}))
    def test_source_copy_missing(self):
        self.assertFalse(s.source_build_supported({'Dockerfile':(b'FROM test\nCOPY pyproject.toml /\n',0o644)}))
    def test_source_copy_other_stage(self):
        self.assertTrue(s.source_build_supported({'Dockerfile':(b'FROM test\nCOPY --from=builder /output /\n',0o644)}))
    def test_source_copy_variable_not_certified(self):
        self.assertFalse(s.source_build_supported({'Dockerfile':(b'FROM test\nCOPY $SOURCE /\n',0o644)}))
    def test_pi_tag_reuse_rejects_changed_runtime(self):
        class GH:
            def fingerprint(self,repo,sha,*args,**kwargs):return sha
        with patch.object(s,'image_ready',return_value={'source_revision':'a'*40}),self.assertRaises(s.Blocked):s.pi_image_reuse(GH(),'b'*40,'amd64','0.14.3')
    def test_pi_tag_reuse_same_runtime(self):
        class GH:
            def fingerprint(self,*args,**kwargs):return 'same'
        with patch.object(s,'image_ready',return_value={'source_revision':'a'*40}):self.assertTrue(s.pi_image_reuse(GH(),'b'*40,'amd64','0.14.3'))
    def test_pi_tag_missing_provenance_refuses_overwrite(self):
        with patch.object(s,'image_ready',return_value={'source_revision':None}),self.assertRaises(s.Blocked):s.pi_image_reuse(None,'b'*40,'amd64','0.14.3')
    def test_semantic_version(self):
        self.assertTrue(s.version_not_older('1.10.0','1.9.0'));self.assertFalse(s.version_not_older('1.9.0','1.10.0'))
    def test_suffix_rejected(self):
        with self.assertRaises(s.Blocked):s.version_not_older('2.12.4-v2','2.12.4-v3')
    def test_pep_prerelease(self):self.assertFalse(s.version_not_older('1.2.0b1','1.2.0'))
    def test_equal_whole_versions_compare_equal_in_every_form(self):
        # PEP 440 says 1.3 == 1.3.0; a rebuild suffix -v<N> or -<N> is post-release N, so the same rule holds for it.
        for a,b in [('1.3','1.3.0'),('1.2.4-v2','1.2.4-2'),('1.2-v2','1.2.0-v2'),('1.2.4-v2','1.2.4.post2')]:
            with self.subTest(a=a,b=b):self.assertEqual((s.version_cmp(a,b),s.version_cmp(b,a)),(0,0))
        # Any two whole versions are ordered, rebuild and PEP 440 forms mixed; an equal one is "not newer", not a tool error.
        self.assertEqual(s.version_cmp('1.2.4rc1','1.2.4-v2'),-1);self.assertEqual(s.version_cmp('1.2.4','1.2.4-v0'),-1)
        with self.assertRaisesRegex(ValueError,'1.2.4-2 is not newer than 1.2.4-v2'):s.require_newer('1.2.4-2','1.2.4-v2')
        # Read by the leading number alone, the rest is unknown: equal leading numbers cannot be ordered.
        with self.assertRaisesRegex(ValueError,'cannot order'):s.version_cmp('1.2.0','1.2.0-foo')
    def test_path_traversal(self):
        for p in ['../x','/etc/passwd','x/../../y','x\\y']:
            with self.subTest(p=p),self.assertRaises(s.Blocked):s.safe_path(p)
    def test_foreign_repository(self):
        with self.assertRaises(s.Blocked):s.safe_repo('attacker/repo')
    def test_archive_filters_ci(self):
        raw=archive({'repo/.github/workflows/a':b'bad','repo/repository.yaml':b'bad','repo/config.yaml':b'ok'})
        self.assertEqual(list(s.context_files(raw,'.')),['config.yaml'])
    def test_archive_traversal(self):
        with self.assertRaises(s.Blocked):s.context_files(archive({'repo/pkg/../../evil':b'x'}),'pkg')
    def test_archive_links(self):
        for kind in [tarfile.SYMTYPE,tarfile.LNKTYPE,tarfile.FIFOTYPE]:
            with self.subTest(kind=kind),self.assertRaises(s.Blocked):s.context_files(archive({'repo/pkg/link':b''},kind),'pkg')
    def test_archive_multi_roots(self):
        with self.assertRaises(s.Blocked):s.context_files(archive({'repo/pkg/a':b'a','other/pkg/b':b'b'}),'pkg')
    def test_config_invalid(self):
        with self.assertRaises(s.Blocked):s.config_from_files({'config.yaml':(b'slug: test\n',0o644)},'config.yaml')
    def test_config_needs_build_method(self):
        with self.assertRaises(s.Blocked):s.config_from_files({'config.yaml':(b'name: Test\nslug: test\nversion: 1.0.0\narch: [amd64]\n',0o644)},'config.yaml')
    def test_downloader_safe_default(self):
        raw=archive();e=entry(raw)
        with tempfile.TemporaryDirectory() as tmp:
            out=d.stage(e,tmp,'amd64',raw=raw);cfg=json.loads((out/'config.yaml').read_text())
            self.assertEqual(cfg['boot'],'manual');self.assertNotIn('image',cfg)
            self.assertIn('@sha256:',(out/'Dockerfile').read_text());self.assertTrue((out/'.woow-source-lock.json').exists())
    def test_downloader_refuses_existing(self):
        raw=archive();e=entry(raw)
        with tempfile.TemporaryDirectory() as tmp:
            (pathlib.Path(tmp)/'test').mkdir();(pathlib.Path(tmp)/'test'/'data').write_text('keep')
            with self.assertRaises(FileExistsError):d.stage(e,tmp,'amd64',raw=raw)
            self.assertEqual((pathlib.Path(tmp)/'test'/'data').read_text(),'keep')
    def test_downloader_wrong_arch(self):
        raw=archive()
        with tempfile.TemporaryDirectory() as tmp,self.assertRaises(ValueError):d.stage(entry(raw),tmp,'aarch64',raw=raw)
    def test_downloader_wrong_hash(self):
        raw=archive()
        with tempfile.TemporaryDirectory() as tmp,self.assertRaises(ValueError):d.stage(entry(raw),tmp,'amd64',raw=raw+b'corrupt')
    def test_downloader_no_source_dockerfile(self):
        raw=archive()
        with tempfile.TemporaryDirectory() as tmp,self.assertRaises(ValueError):d.stage(entry(raw),tmp,'amd64',source_build=True,raw=raw)
    def test_downloader_preserves_original_dockerfile(self):
        raw=archive({'repo/pkg/config.yaml':b'name: Test\nslug: test\nversion: 1.0.0\narch: [amd64]\nimage: ghcr.io/example/test\n','repo/pkg/Dockerfile':b'FROM original:1\n'})
        with tempfile.TemporaryDirectory() as tmp:
            out=d.stage(entry(raw),tmp,'amd64',raw=raw);self.assertEqual((out/'Dockerfile.source').read_text(),'FROM original:1\n')
    def test_notification_needs_receipt(self):
        e=entry(archive());e['publisher_run_id']=None
        with self.assertRaises(s.Blocked):s.validate_entry(None,'WOOWTECH/test',{'id':'test','source_path':'pkg','config_file':'config.yaml'},e)
    def test_notification_identity(self):
        e=entry(archive());e['repository']='attacker/repo'
        with self.assertRaises(s.Blocked):s.validate_entry(None,'WOOWTECH/test',{'id':'test','source_path':'pkg','config_file':'config.yaml'},e)
    def test_notification_incomplete_workflow(self):
        class GH:
            def api(self,*args):return {'conclusion':None,'status':'in_progress'}
        with self.assertRaises(s.Blocked):s.validate_entry(GH(),'WOOWTECH/test',{'id':'test','source_path':'pkg','config_file':'config.yaml'},entry(archive()))
    def test_notification_wrong_workflow(self):
        class GH:
            def api(self,*args):return {'conclusion':'success','status':'completed','path':'.github/workflows/other.yml'}
        with self.assertRaises(s.Blocked):s.validate_entry(GH(),'WOOWTECH/test',{'id':'test','source_path':'pkg','config_file':'config.yaml'},entry(archive()))
    def test_notification_wrong_branch(self):
        class GH:
            def api(self,*args):return {'conclusion':'success','status':'completed','path':'.github/workflows/woow-addon-sync.yml','event':'workflow_dispatch','head_repository':{'full_name':'WOOWTECH/test'},'head_branch':'topic'}
        with self.assertRaisesRegex(s.Blocked,'default branch'):s.validate_entry(GH(),'WOOWTECH/test',{'id':'test','source_path':'pkg','config_file':'config.yaml'},entry(archive()),'main')
    def policy_gh(self,releases=(),tags=None,compare='ahead',runs=None):
        class GH:
            calls=[]
            def api(self,repo,path):
                self.calls.append(path)
                if path.startswith('releases'):return list(releases)
                if path.startswith('commits/'):return {'sha':(tags or {})[path.split('/',1)[1]]}
                if path.startswith('compare/'):return {'status':compare}
                if '/runs' in path:return {'workflow_runs':runs or []}
                raise AssertionError(path)
            def fingerprint(self,*args,**kwargs):return 'material'
        return GH()
    def own_release_gh(self,releases,tags,recent=None):
        """releases {tag: Release}; tags {tag: commit}; recent: what releases?per_page=30 lists (default every Release)."""
        class GH:
            calls=[]
            def api(self,repo,path):
                self.calls.append(path)
                if path.startswith('releases/tags/'):
                    tag=s.urllib.parse.unquote(path[len('releases/tags/'):])
                    if tag not in releases:raise s.Blocked('GitHub '+repo+' HTTP 404')
                    return {'tag_name':tag,**releases[tag]}
                if path.startswith('releases?'):return [{'tag_name':k,**v} for k,v in releases.items()] if recent is None else recent
                if path.startswith('git/ref/tags/'):
                    tag=s.urllib.parse.unquote(path[len('git/ref/tags/'):])
                    if tag not in tags:raise s.Blocked('GitHub '+repo+' HTTP 404')
                    return {'object':{'type':'commit','sha':tags[tag]}}
                if path.startswith('commits/'):return {'sha':tags[s.urllib.parse.unquote(path[len('commits/'):])]}
                if '/runs' in path:return {'workflow_runs':[]}
                raise AssertionError(path)
            def fingerprint(self,*args,**kwargs):return 'material'
        return GH()
    MULTI={'ref_policy':'release','required_workflows':[],'components':[{'id':'test'},{'id':'other'}]}
    def test_release_policy_accepts_the_add_ons_own_release_at_the_commit(self):
        e=entry(archive())
        for provider,tag in ((self.MULTI,'test-v1.0.0'),({'ref_policy':'release','required_workflows':[],'components':[{'id':'test'}]},'v1.0.0')):
            with self.subTest(tag=tag):
                gh=self.own_release_gh({tag:{}},{tag:'a'*40})
                s.enforce_source_policy(gh,'WOOWTECH/test',provider,{'id':'test','source_path':'pkg'},e)
    def test_release_policy_rejects_a_commit_without_the_add_ons_own_release(self):
        # #232: a sibling's Release on the same commit does not count, nor does a Release of another version.
        e=entry(archive())
        cases={'sibling only':({'other-v2.0.0':{}},{'other-v2.0.0':'a'*40}),
               'another version':({'test-v0.9.0':{}},{'test-v0.9.0':'a'*40}),
               'own tag on another commit':({'test-v1.0.0':{}},{'test-v1.0.0':'b'*40}),
               'prerelease':({'test-v1.0.0':{'prerelease':True}},{'test-v1.0.0':'a'*40}),
               'draft':({'test-v1.0.0':{'draft':True}},{'test-v1.0.0':'a'*40}),
               'none':({},{})}
        for name,(releases,tags) in cases.items():
            with self.subTest(name),self.assertRaisesRegex(s.Blocked,'stable Release'):
                s.enforce_source_policy(self.own_release_gh(releases,tags),'WOOWTECH/test',self.MULTI,{'id':'test','source_path':'pkg'},e)
    def test_release_policy_finds_an_own_release_older_than_the_recent_releases(self):
        recent=[{'tag_name':f'other-v{n}.0.0'} for n in range(30)]
        gh=self.own_release_gh({'test-v1.0.0':{}},{'test-v1.0.0':'a'*40},recent=recent)
        s.enforce_source_policy(gh,'WOOWTECH/test',self.MULTI,{'id':'test','source_path':'pkg'},entry(archive()))
    def test_release_policy_keeps_the_commit_check_for_a_prerelease_channel(self):
        provider={'ref_policy':'release','required_workflows':[],'components':[{'id':'test','channel':'prerelease'},{'id':'other'}]}
        comp={'id':'test','source_path':'pkg','channel':'prerelease'}
        gh=self.own_release_gh({'other-v2.0.0':{}},{'other-v2.0.0':'a'*40})
        s.enforce_source_policy(gh,'WOOWTECH/test',provider,comp,entry(archive()))
        with self.assertRaisesRegex(s.Blocked,'stable Release'):
            s.enforce_source_policy(self.own_release_gh({'other-v2.0.0':{'prerelease':True}},{'other-v2.0.0':'a'*40}),'WOOWTECH/test',provider,comp,entry(archive()))
    def test_main_policy_rejects_snapshot_off_default_branch(self):
        for status in ['diverged','behind']:
            with self.subTest(status=status),self.assertRaisesRegex(s.Blocked,'default branch'):
                s.enforce_source_policy(self.policy_gh(compare=status),'WOOWTECH/test',{'ref_policy':'main','default_branch':'main'},{'source_path':'pkg'},entry(archive()))
    def test_store_registry_ci_is_enforced(self):
        failed=[{'id':2,'head_sha':'a'*40,'event':'push','status':'completed','conclusion':'failure'}]
        with self.assertRaisesRegex(s.Blocked,'CI failed'):
            s.enforce_source_policy(self.policy_gh(runs=failed),'WOOWTECH/test',{'default_branch':'main','required_workflows':['.github/workflows/ci.yml']},{'source_path':'pkg'},entry(archive()))
        running=[{'id':3,'head_sha':'a'*40,'event':'push','status':'in_progress','conclusion':None}]
        with self.assertRaises(s.Deferred):
            s.enforce_source_policy(self.policy_gh(runs=running),'WOOWTECH/test',{'default_branch':'main','required_workflows':['.github/workflows/ci.yml']},{'source_path':'pkg'},entry(archive()))
    def test_consumer_ci_running_waits_and_keeps_previous(self):
        raw=archive();e=entry(raw)
        class GH:
            def outbox(self,repo):return {'components':{'test':e}}
        registry={'providers':{'WOOWTECH/test':{'components':[{'id':'test','source_path':'pkg','config_file':'config.yaml','store_path':'test'}]}}}
        with tempfile.TemporaryDirectory() as tmp,patch.object(s,'validate_entry'),patch.object(s,'enforce_source_policy',side_effect=s.Deferred('CI still running: ci.yml')):
            target=pathlib.Path(tmp)/'test';target.mkdir();(target/'config.yaml').write_text('slug: test\nversion: 0.9.0\n')
            report,catalog=s.consume(GH(),registry,tmp)
            self.assertEqual(report[0]['state'],'waiting');self.assertIn('0.9.0',(target/'config.yaml').read_text());self.assertEqual(catalog['components'],{})
    def test_consumer_does_not_restore_store_excluded_addons(self):
        raw=archive();e=entry(raw);kept={**e,'id':'kept'}
        class GH:
            def outbox(self,repo):return {'components':{'test':e,'kept':kept}}
            def api(self,repo,path):return {'conclusion':'success','status':'completed','path':'.github/workflows/woow-addon-sync.yml','event':'push','head_repository':{'full_name':repo}}
            def fingerprint(self,*args,**kwargs):return 'fp'
        components=[self.release_component('test','pkg',store_enabled=False),self.release_component('kept','kept')]
        registry={'providers':{'WOOWTECH/test':{'components':components}}}
        for only in (None,['test','kept'],['test']):
            with self.subTest(only=only),tempfile.TemporaryDirectory() as tmp,patch.object(s,'enforce_source_policy'),patch.object(s,'source_archive',return_value=raw),patch.object(s,'image_ready',return_value=e['images']['amd64']):
                root=pathlib.Path(tmp);(root/'.addon-sync').mkdir();(root/'kept').mkdir()
                marker=root/'kept/config.yaml';marker.write_text('slug: kept\nversion: 1.0.0\n')
                (root/'.addon-sync/catalog.json').write_text(json.dumps({'schema':1,'components':{'kept':kept}}))
                report,catalog=s.consume(GH(),registry,root,only=only)
                self.assertFalse((root/'test').exists(),'a source notification restored the delisted add-on')
                self.assertEqual(catalog['components'],{'kept':kept})
                self.assertEqual(marker.read_text(),'slug: kept\nversion: 1.0.0\n')
                self.assertEqual(report,[] if only==['test'] else [{'id':'kept','state':'unchanged'}])
                self.assertEqual(catalog['catalog_id'],s.digest(s.canonical({'kept':kept})))
    def test_store_exclusion_keeps_source_publication_and_releases_enabled(self):
        raw=archive();component=self.release_component('test','pkg',store_enabled=False)
        for policy in ('main','release'):
            with self.subTest(policy=policy),patch.object(s,'source_archive',return_value=raw),patch.object(s,'image_ready',return_value={'digest':'sha256:'+'a'*64}):
                registry={'providers':{'WOOWTECH/test':{'ref_policy':policy,'components':[component]}}}
                report,outbox=s.publish(self.publish_gh(),registry,'WOOWTECH/test')
                self.assertEqual(report[0]['state'],'ready',report)
                self.assertIn('test',outbox['components'])
        gh=self.release_gh({'pkg/config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n'})
        report=s.release(gh,registry,'WOOWTECH/test','a'*40,apply=True)
        self.assertEqual(report,[{'id':'test','state':'released','tag':'v1.2.0','version':'1.2.0'}])
        self.assertEqual([c['tag_name'] for c in gh.created],['v1.2.0'])
    def test_summary_annotations_cannot_inject_commands(self):
        out=io.StringIO()
        with patch('sys.stdout',out),patch.dict(s.os.environ,{},clear=False):
            s.os.environ.pop('GITHUB_STEP_SUMMARY',None)
            s.summary([{'id':'test','state':'blocked','reason':'bad\n::error::injected'},{'id':'ok','state':'unchanged'}])
        warnings=[l for l in out.getvalue().splitlines() if l.startswith('::')]
        self.assertEqual(len(warnings),1);self.assertIn('%0A',warnings[0]);self.assertNotIn('ok:',warnings[0])
    def test_rebrand_state_idempotent_for_unrelated_store_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp);store=root/'store';target=root/'private';(store/'.addon-sync').mkdir(parents=True);target.mkdir()
            (store/'.addon-sync/catalog.json').write_text(json.dumps({'schema':1,'components':{},'catalog_id':s.digest(s.canonical({}))}));(store/'.addon-sync/download_addon.py').write_text('# v1\n')
            self.assertEqual(mirror.render(store,target,'a'*40)['app_store_commit'],'a'*40)
            self.assertEqual(mirror.render(store,target,'b'*40)['app_store_commit'],'a'*40)
            (store/'.addon-sync/download_addon.py').write_text('# v2\n')
            self.assertEqual(mirror.render(store,target,'c'*40)['app_store_commit'],'c'*40)
    def test_consumer_downgrade_preserves_files(self):
        raw=archive();e=entry(raw)
        class GH:
            def outbox(self,repo):return {'components':{'test':e}}
        registry={'providers':{'WOOWTECH/test':{'components':[{'id':'test','source_path':'pkg','config_file':'config.yaml','store_path':'test'}]}}}
        with tempfile.TemporaryDirectory() as tmp,patch.object(s,'validate_entry'),patch.object(s,'enforce_source_policy'):
            target=pathlib.Path(tmp)/'test';target.mkdir();(target/'config.yaml').write_text('slug: test\nversion: 2.0.0\n')
            report,catalog=s.consume(GH(),registry,tmp)
            self.assertEqual(report[0]['state'],'blocked');self.assertEqual(catalog['components'],{});self.assertIn('2.0.0',(target/'config.yaml').read_text())
    def test_consumer_idempotent(self):
        raw=archive();e=entry(raw)
        class GH:
            def outbox(self,repo):return {'components':{'test':e}}
        registry={'providers':{'WOOWTECH/test':{'components':[{'id':'test','source_path':'pkg','config_file':'config.yaml','store_path':'test'}]}}}
        with tempfile.TemporaryDirectory() as tmp,patch.object(s,'validate_entry'),patch.object(s,'enforce_source_policy'),patch.object(s,'source_archive',return_value=raw),patch.object(s,'image_ready',return_value=e['images']['amd64']):
            r,first=s.consume(GH(),registry,tmp);r,second=s.consume(GH(),registry,tmp)
            self.assertEqual(first,second);self.assertEqual(r[0]['state'],'unchanged')
    def test_consumer_failed_policy_keeps_previous(self):
        raw=archive();e=entry(raw)
        class GH:
            def outbox(self,repo):return {'components':{'test':e}}
        registry={'providers':{'WOOWTECH/test':{'components':[{'id':'test','source_path':'pkg','config_file':'config.yaml','store_path':'test'}]}}}
        with tempfile.TemporaryDirectory() as tmp,patch.object(s,'validate_entry'),patch.object(s,'enforce_source_policy'),patch.object(s,'source_archive',return_value=raw),patch.object(s,'image_ready',return_value=e['images']['amd64']):
            root=pathlib.Path(tmp);target=root/'test';target.mkdir();(target/'config.yaml').write_text('slug: test\nversion: 0.9.0\n')
            policy=root/'.github/scripts/sidebar_titles.py';policy.parent.mkdir(parents=True);policy.write_text('TITLES={"test":"Test"}\ndef normalize(*args):raise ValueError("broken policy")\n')
            report,catalog=s.consume(GH(),registry,tmp);self.assertEqual(report[0]['state'],'blocked');self.assertIn('0.9.0',(target/'config.yaml').read_text());self.assertEqual(catalog['components'],{})
    def publish_gh(self,runs=(),configs=('pkg/config.yaml',)):
        class GH:
            def head(self,repo):return 'main','b'*40
            def content(self,repo,path,ref):
                if path not in configs:raise s.Blocked('GitHub '+repo+'/contents HTTP 404')
                return b'slug: test\n'
            def api(self,repo,path):
                if path=='releases/latest':return {'tag_name':'v1.0.0'}
                if path=='commits/v1.0.0':return {'sha':'a'*40}
                # A single-add-on source: its own Release v1.0.0 (#232).
                if path=='releases?per_page=100':return [{'tag_name':'v1.0.0'}]
                if path=='git/ref/tags/v1.0.0':return {'object':{'type':'commit','sha':'a'*40}}
                if '/runs' in path:return {'workflow_runs':[r for r in runs if 'head_sha=' not in path or r['head_sha'] in path]}
                raise AssertionError(path)
            def outbox(self,repo):return {'schema':1,'repository':repo,'components':{}}
            def fingerprint(self,repo,sha,*args,**kwargs):return 'fp-'+sha
        return GH()
    def test_publish_follows_the_given_registry_policy(self):
        raw=archive();component={'id':'test','source_path':'pkg','config_file':'config.yaml'}
        with patch.object(s,'source_archive',return_value=raw),patch.object(s,'image_ready',return_value={'digest':'sha256:'+'a'*64}):
            for policy,sha in [('main','b'*40),('release','a'*40)]:
                with self.subTest(policy=policy):
                    registry={'providers':{'WOOWTECH/test':{'ref_policy':policy,'components':[component]}}}
                    report,outbox=s.publish(self.publish_gh(),registry,'WOOWTECH/test')
                    self.assertEqual(report[0]['state'],'ready');self.assertEqual(outbox['components']['test']['source_sha'],sha)
            registry={'providers':{'WOOWTECH/test':{'ref_policy':'main','required_workflows':['.github/workflows/ci.yml'],'components':[component]}}}
            failed=[{'id':1,'head_sha':'b'*40,'event':'push','status':'completed','conclusion':'failure'}]
            report,outbox=s.publish(self.publish_gh(failed),registry,'WOOWTECH/test')
            self.assertEqual(report[0]['state'],'blocked');self.assertEqual(outbox['components'],{})
    def test_publish_moves_unchanged_context_to_the_release_commit(self):
        # Switching a source to ref_policy release must not leave a main snapshot in the outbox just because the files match.
        raw=archive();component={'id':'test','source_path':'pkg','config_file':'config.yaml'}
        gh=self.publish_gh();gh.fingerprint=lambda *args,**kwargs:'same'
        gh.outbox=lambda repo:{'schema':1,'repository':repo,'components':{'test':{**entry(raw),'source_sha':'b'*40,'context_fingerprint':'same','material_fingerprint':'same'}}}
        with patch.object(s,'source_archive',return_value=raw),patch.object(s,'image_ready',return_value={'digest':'sha256:'+'a'*64}):
            report,outbox=s.publish(gh,{'providers':{'WOOWTECH/test':{'ref_policy':'release','components':[component]}}},'WOOWTECH/test')
            self.assertEqual(report[0]['state'],'ready');self.assertEqual(outbox['components']['test']['source_sha'],'a'*40)
            report,outbox=s.publish(gh,{'providers':{'WOOWTECH/test':{'ref_policy':'main','components':[component]}}},'WOOWTECH/test')
            self.assertEqual(report[0]['state'],'unchanged')
    def test_publish_refreshes_an_unchanged_context_whose_archive_identity_changed(self):
        # A repository rename changes codeload's tarball root directory, so the same commit gives other archive bytes.
        raw=archive();component={'id':'test','source_path':'pkg','config_file':'config.yaml'}
        registry={'providers':{'WOOWTECH/test':{'ref_policy':'main','components':[component]}}}
        current={**entry(raw),'source_sha':'b'*40,'context_fingerprint':'same','material_fingerprint':'same'}
        for name,previous in [('archive',{**current,'archive_sha256':'sha256:'+'0'*64}),('repository',{**current,'repository':'WOOWTECH/old'})]:
            with self.subTest(changed=name):
                gh=self.publish_gh();gh.fingerprint=lambda *args,**kwargs:'same'
                gh.outbox=lambda repo,previous=previous:{'schema':1,'repository':repo,'components':{'test':previous}}
                with patch.object(s,'source_archive',return_value=raw) as fetched,patch.object(s,'image_ready',return_value={'digest':'sha256:'+'a'*64}):
                    report,outbox=s.publish(gh,registry,'WOOWTECH/test')
                self.assertEqual(report[0],{'id':'test','state':'ready','version':'1.0.0'})
                refreshed=outbox['components']['test']
                self.assertEqual((refreshed['repository'],refreshed['archive_sha256'],refreshed['source_sha'],refreshed['version']),('WOOWTECH/test',s.digest(raw),'b'*40,'1.0.0'))
                self.assertEqual(fetched.call_args.args,('WOOWTECH/test','b'*40))
    def test_publish_keeps_an_identical_notification_unchanged(self):
        raw=archive();component={'id':'test','source_path':'pkg','config_file':'config.yaml'}
        gh=self.publish_gh();gh.fingerprint=lambda *args,**kwargs:'same'
        previous={**entry(raw),'source_sha':'b'*40,'context_fingerprint':'same','material_fingerprint':'same'}
        gh.outbox=lambda repo:{'schema':1,'repository':repo,'components':{'test':previous}}
        with patch.object(s,'source_archive',return_value=raw),patch.object(s,'image_ready',side_effect=AssertionError('no image check for an unchanged entry')):
            report,outbox=s.publish(gh,{'providers':{'WOOWTECH/test':{'ref_policy':'main','components':[component]}}},'WOOWTECH/test')
        self.assertEqual(report,[{'id':'test','state':'unchanged'}]);self.assertEqual(outbox['components']['test'],previous)
    def test_publish_does_not_download_when_the_context_changed_anyway(self):
        # The archive check only adds a download where publish previously downloaded nothing.
        raw=archive();component={'id':'test','source_path':'pkg','config_file':'config.yaml'}
        gh=self.publish_gh()
        gh.outbox=lambda repo:{'schema':1,'repository':repo,'components':{'test':{**entry(raw),'context_fingerprint':'old','material_fingerprint':'fp-'+'b'*40}}}
        with patch.object(s,'source_archive',return_value=raw) as fetched,patch.object(s,'image_ready',return_value={'digest':'sha256:'+'a'*64}):
            report,_=s.publish(gh,{'providers':{'WOOWTECH/test':{'ref_policy':'main','components':[component]}}},'WOOWTECH/test')
        self.assertEqual(report[0]['state'],'ready');self.assertEqual(fetched.call_count,1)
    def consume_with_catalog(self,previous,e,raw):
        class GH:
            def outbox(self,repo):return {'components':{'test':e}}
            def api(self,repo,path):
                if path.startswith('compare/'):return {'status':'ahead'}
                raise AssertionError(path)
        registry={'providers':{'WOOWTECH/test':{'components':[{'id':'test','source_path':'pkg','config_file':'config.yaml','store_path':'test'}]}}}
        with tempfile.TemporaryDirectory() as tmp,patch.object(s,'validate_entry') as validated,patch.object(s,'enforce_source_policy'),patch.object(s,'source_archive',return_value=raw),patch.object(s,'image_ready',return_value=e['images']['amd64']):
            root=pathlib.Path(tmp);(root/'.addon-sync').mkdir()
            (root/'.addon-sync/catalog.json').write_text(json.dumps({'schema':1,'components':{'test':{**previous,'store_path':'test'}}}))
            store=root/'test';store.mkdir();(store/'config.yaml').write_text('slug: test\nversion: 1.0.0\n')
            report,catalog=s.consume(GH(),registry,tmp)
            return report,catalog,validated.call_count,(store/'config.yaml').read_text()
    def test_consumer_resyncs_a_same_version_entry_whose_archive_identity_changed(self):
        raw=archive();e=entry(raw)
        for name,previous in [('repository',{**e,'repository':'WOOWTECH/old','archive_sha256':'sha256:'+'0'*64}),
                              ('archive',{**e,'archive_sha256':'sha256:'+'0'*64}),('source_sha',{**e,'source_sha':'c'*40})]:
            with self.subTest(changed=name):
                report,catalog,validated,config=self.consume_with_catalog(previous,e,raw)
                self.assertEqual(report[0],{'id':'test','state':'synced','version':'1.0.0'})
                self.assertEqual(validated,1);self.assertEqual(catalog['components']['test'],{**e,'store_path':'test'})
                self.assertIn('image: ghcr.io/example/test',config)
    def test_consumer_keeps_an_identical_entry_unchanged(self):
        raw=archive();e=entry(raw)
        report,catalog,validated,config=self.consume_with_catalog(e,e,raw)
        self.assertEqual(report,[{'id':'test','state':'unchanged'}]);self.assertEqual(validated,0)
        self.assertEqual(config,'slug: test\nversion: 1.0.0\n')
    def test_consumer_still_blocks_a_refreshed_entry_whose_archive_does_not_match(self):
        raw=archive();e={**entry(raw),'archive_sha256':'sha256:'+'1'*64}
        previous={**entry(raw),'repository':'WOOWTECH/old','archive_sha256':'sha256:'+'0'*64}
        report,catalog,validated,config=self.consume_with_catalog(previous,e,raw)
        self.assertEqual(report,[{'id':'test','state':'blocked','reason':'Source archive checksum mismatch'}])
        self.assertEqual(catalog['components']['test'],{**previous,'store_path':'test'});self.assertEqual(config,'slug: test\nversion: 1.0.0\n')
    def test_publish_reads_a_release_from_before_a_move_at_the_previous_path(self):
        # releases/latest predates the move until the next Release: its context is previous_config's directory.
        raw=archive();component={'id':'test','source_path':'addon','config_file':'config.yaml','previous_config':'pkg/config.yaml'}
        with patch.object(s,'source_archive',return_value=raw),patch.object(s,'image_ready',return_value={'digest':'sha256:'+'a'*64}):
            report,outbox=s.publish(self.publish_gh(),{'providers':{'WOOWTECH/test':{'ref_policy':'release','components':[component]}}},'WOOWTECH/test')
        self.assertEqual(report[0]['state'],'ready',report)
        self.assertEqual((outbox['components']['test']['source_path'],outbox['components']['test']['config_file']),('pkg','config.yaml'))
    def test_consumer_accepts_a_notification_from_before_a_move(self):
        # The outbox entry publish wrote from a Release before the move names previous_config's directory.
        raw=archive();e=entry(raw)
        class GH:
            def outbox(self,repo):return {'components':{'test':e}}
            def api(self,repo,path):return {'conclusion':'success','status':'completed','path':'.github/workflows/woow-addon-sync.yml','event':'push','head_repository':{'full_name':repo}}
            def fingerprint(self,repo,sha,subdir,material=False):return 'fp' if subdir=='pkg' else 'other'
        component={'id':'test','source_path':'addon','config_file':'config.yaml','store_path':'test','previous_config':'pkg/config.yaml'}
        with tempfile.TemporaryDirectory() as tmp,patch.object(s,'enforce_source_policy') as policy,patch.object(s,'source_archive',return_value=raw),patch.object(s,'image_ready',return_value=e['images']['amd64']):
            report,catalog=s.consume(GH(),{'providers':{'WOOWTECH/test':{'components':[component]}}},tmp)
        self.assertEqual(report[0]['state'],'synced',report);self.assertEqual(policy.call_args.args[3]['source_path'],'pkg')
    def test_consumer_writes_a_renamed_config_under_the_registry_name(self):
        # A notification from before a move from pkg/config.yml to addon/config.yaml: the Store gets config.yaml, and the
        # config.yml an earlier sync left there is gone, so no stale file waits for the next publish.
        body=b'name: Test\nslug: test\nversion: 1.0.0\narch: [amd64]\nimage: ghcr.io/example/test\nboot: auto\n'
        raw=archive({'repo/pkg/config.yml':body});files=s.context_files(raw,'pkg')
        e=dict(entry(archive()),config_file='config.yml',config_sha256=s.digest(files['config.yml'][0]),archive_sha256=s.digest(raw))
        class GH:
            def outbox(self,repo):return {'components':{'test':e}}
            def api(self,repo,path):return {'conclusion':'success','status':'completed','path':'.github/workflows/woow-addon-sync.yml','event':'push','head_repository':{'full_name':repo}}
            def fingerprint(self,repo,sha,subdir,material=False):return 'fp'
        component={'id':'test','source_path':'addon','config_file':'config.yaml','store_path':'test','previous_config':'pkg/config.yml'}
        registry={'providers':{'WOOWTECH/test':{'components':[component]}}}
        with tempfile.TemporaryDirectory() as tmp,patch.object(s,'enforce_source_policy'),patch.object(s,'source_archive',return_value=raw),patch.object(s,'image_ready',return_value=e['images']['amd64']):
            store=pathlib.Path(tmp)/'test';store.mkdir();(store/'config.yml').write_text('slug: test\nversion: 0.9.0\n')
            report,_=s.consume(GH(),registry,tmp)
            self.assertEqual(report[0]['state'],'synced',report)
            self.assertEqual(sorted(p.name for p in store.iterdir()),['config.yaml']);self.assertEqual((store/'config.yaml').read_bytes(),body)
            # The Store's version is still read before a sync (the downgrade guard) under the registry's name.
            (pathlib.Path(tmp)/'.addon-sync/catalog.json').unlink();(store/'config.yaml').write_text('slug: test\nversion: 2.0.0\n')
            report,_=s.consume(GH(),registry,tmp)
            self.assertEqual(report[0].get('reason'),'Store ahead of source; downgrade refused',report)
    def test_publisher_workflow_reads_current_store_registry(self):
        # Source repos call this workflow at @main, so a registry change reaches every publisher without touching a source repo.
        path=pathlib.Path(__file__).resolve().parent.parent/'.github/workflows/woow-addon-publish.yml'
        workflow=s.yaml.safe_load(path.read_text(encoding='utf-8'))
        self.assertIn('workflow_call',workflow.get('on',workflow.get(True)))
        (job,)=workflow['jobs'].values()
        self.assertEqual(job['permissions'],{'contents':'write','actions':'read'})
        steps=job['steps'];tooling=next(x for x in steps if x.get('with',{}).get('repository')=='WOOWTECH/Woow_HA_App_Store')
        self.assertEqual(tooling['with']['ref'],'main');self.assertIs(tooling['with']['persist-credentials'],False)
        root=tooling['with']['path'];commands='\n'.join(x.get('run','') for x in steps)
        self.assertIn('addon_sync.py publish --registry '+root+'/.addon-sync/registry.json --apply',commands)
        self.assertNotIn('secrets.',path.read_text(encoding='utf-8').replace('secrets.GITHUB_TOKEN',''))
        # The caller's own notify job dispatches to the Store; it reads this output, never a secret passed in here.
        publish=next(x for x in steps if 'addon_sync.py publish' in x.get('run',''))
        self.assertEqual(job['outputs'],{'ready':'${{ steps.'+publish['id']+'.outputs.ready }}'})
        self.assertEqual(workflow['on']['workflow_call']['outputs']['ready']['value'],'${{ jobs.publish.outputs.ready }}')
    def test_publish_reports_ready_only_for_a_new_notification(self):
        for states,expected in [(['ready','unchanged'],'true'),(['unchanged','waiting','blocked','excluded'],'false'),([],'false')]:
            with self.subTest(states=states),tempfile.TemporaryDirectory() as t:
                out=pathlib.Path(t)/'out';registry=pathlib.Path(t)/'registry.json';registry.write_text('{}')
                with patch.object(s,'publish',return_value=([{'id':str(i),'state':x,'reason':'r'} for i,x in enumerate(states)],{})),patch.object(s,'GitHub'),\
                    patch.dict('os.environ',{'GITHUB_OUTPUT':str(out)}),patch('sys.argv',['addon_sync.py','publish','--registry',str(registry)]),patch('builtins.print'):
                    try:s.main()
                    except SystemExit:pass
                self.assertEqual(out.read_text(),'ready='+expected+'\n')
    def test_store_sync_pushes_main_only_with_the_environment_deploy_key(self):
        # Store main requires a reviewed PR; only this deploy key bypasses it, and only main runs can read it from store-sync.
        path=pathlib.Path(__file__).resolve().parent.parent/'.github/workflows/sync-upstreams.yml'
        workflow=s.yaml.safe_load(path.read_text(encoding='utf-8'))
        self.assertEqual(workflow['permissions'],{'contents':'read','actions':'read'})
        (job,)=workflow['jobs'].values()
        self.assertEqual(job['environment'],'store-sync');self.assertNotIn('permissions',job)
        checkout=next(x for x in job['steps'] if x.get('uses','').startswith('actions/checkout@'))
        self.assertEqual(checkout['with']['ssh-key'],'${{ secrets.STORE_SYNC_DEPLOY_KEY }}')
    def release_gh(self,configs,released=(),tags=None,compare='ahead',listing=()):
        # listing: the Releases page, [{'tag_name', 'prerelease'}].
        # tags: name -> (object type, commit); an annotated tag object points at the commit.
        tags=tags or {}
        class GH:
            def __init__(self):self.created=[]
            def head(self,repo):return 'main','c'*40
            def content(self,repo,path,ref):
                assert ref=='a'*40
                if path not in configs:raise s.Blocked('GitHub '+repo+'/contents HTTP 404')
                return configs[path].encode()
            def api(self,repo,path,data=None,method=None):
                if data is not None:
                    self.created.append(data);return {'tag_name':data['tag_name']}
                if path.startswith('compare/'):return {'status':compare}
                if path.startswith('releases/tags/'):
                    if path.split('/',2)[2] in released:return {'tag_name':path.split('/',2)[2]}
                    raise s.Blocked('GitHub '+repo+'/'+path+' HTTP 404')
                if path.startswith('git/ref/tags/'):
                    name=path.split('/',3)[3]
                    if name not in tags:raise s.Blocked('GitHub '+repo+'/'+path+' HTTP 404')
                    kind,commit=tags[name]
                    return {'object':{'type':kind,'sha':commit if kind=='commit' else 't'*40}}
                if path=='git/tags/'+'t'*40:return {'object':{'type':'commit','sha':next(c for k,c in tags.values() if k=='tag')}}
                if path.startswith('releases?per_page=100'):
                    # GitHub pages the Releases list: 100 per page, page=1 when not given, newest first.
                    page=int(path.partition('&page=')[2] or 1)
                    return [dict({'draft':False,'prerelease':False},**r) for r in listing[(page-1)*100:page*100]]
                raise AssertionError(path)
        return GH()
    def release_component(self,cid,path,**extra):
        return {'id':cid,'source_path':path,'config_file':'config.yaml','store_path':cid,'channel':'stable','enabled':True,**extra}
    def single(self):return {'providers':{'WOOWTECH/test':{'components':[self.release_component('test','.')]}}}
    def test_release_tags_a_single_addon_with_its_version(self):
        gh=self.release_gh({'config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n'})
        report=s.release(gh,self.single(),'WOOWTECH/test','a'*40,apply=True)
        self.assertEqual(report,[{'id':'test','state':'released','tag':'v1.2.0','version':'1.2.0'}])
        (created,)=gh.created
        self.assertEqual((created['tag_name'],created['target_commitish'],created['make_latest']),('v1.2.0','a'*40,'true'))
        self.assertFalse(created.get('prerelease') or created.get('draft'))
    def test_release_leaves_an_already_released_version_alone(self):
        gh=self.release_gh({'config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n'},released={'v1.2.0'})
        report=s.release(gh,self.single(),'WOOWTECH/test','a'*40,apply=True)
        self.assertEqual(report[0]['state'],'already-released');self.assertEqual(gh.created,[])
    def test_release_tags_each_bumped_addon_of_a_multi_addon_repository(self):
        # Addons with independent versions: one Release per bumped stable addon, all on the same commit.
        gh=self.release_gh({'one/config.yaml':'name: One\nslug: one\nversion: 1.0.0\n','two/config.yaml':'name: Two\nslug: two\nversion: 2.1.0\n'},released={'one-v1.0.0'})
        components=[self.release_component('one','one'),self.release_component('two','two'),
            self.release_component('beta','beta',channel='prerelease'),self.release_component('off','off',enabled=False,reason='retired')]
        report=s.release(gh,{'providers':{'WOOWTECH/test':{'components':components}}},'WOOWTECH/test','a'*40,apply=True)
        self.assertEqual([(r['id'],r['state'],r.get('tag')) for r in report],
            [('one','already-released','one-v1.0.0'),('two','released','two-v2.1.0'),('beta','excluded',None),('off','excluded',None)])
        self.assertEqual([c['tag_name'] for c in gh.created],['two-v2.1.0'])
    def listed_release(self,components,released=()):
        # Pipeline #91: mirror-sync passes the ids that passed the upgrade comparison; 'one' and 'two' are both bumped.
        gh=self.release_gh({'one/config.yaml':'name: One\nslug: one\nversion: 1.0.0\n','two/config.yaml':'name: Two\nslug: two\nversion: 2.1.0\n'},released=released)
        registry={'providers':{'WOOWTECH/test':{'components':[self.release_component('one','one'),self.release_component('two','two'),
            self.release_component('beta','beta',channel='prerelease')]}}}
        report=s.release(gh,registry,'WOOWTECH/test','a'*40,apply=True,components=components)
        return report,[c['tag_name'] for c in gh.created]
    def test_release_with_listed_components_releases_only_those(self):
        report,created=self.listed_release(['two'])
        self.assertEqual(created,['two-v2.1.0'])
        self.assertEqual([(r['id'],r['state']) for r in report],[('one','not-listed'),('two','released'),('beta','not-listed')])
        self.assertFalse(any('warning' in r for r in report))
    def test_release_with_an_empty_list_releases_nothing(self):
        report,created=self.listed_release([])
        self.assertEqual(created,[]);self.assertEqual({r['state'] for r in report},{'not-listed'})
    def test_release_without_a_list_releases_every_bumped_component(self):
        self.assertEqual(self.listed_release(None)[1],['one-v1.0.0','two-v2.1.0'])
        self.assertEqual(s.release_components(''),None);self.assertEqual(s.release_components('  '),None)
    def test_release_ignores_listed_ids_that_are_unchanged_unknown_or_not_released_here_with_a_warning(self):
        report,created=self.listed_release(['one','two','beta','gone','gone'],released={'one-v1.0.0'})
        self.assertEqual(created,['two-v2.1.0'])
        states=[(r['id'],r['state']) for r in report]
        self.assertEqual(states,[('one','already-released'),('two','released'),('beta','excluded'),('gone','unknown-component')])
        self.assertEqual([r['id'] for r in report if 'warning' in r],['one','beta','gone'])
        self.assertFalse(any(r['state']=='blocked' for r in report))
        out=io.StringIO()
        with patch.dict(os.environ,{'GITHUB_STEP_SUMMARY':''}),contextlib.redirect_stdout(out):s.summary(report)
        warnings=[line for line in out.getvalue().splitlines() if line.startswith('::warning ')]
        self.assertEqual(len(warnings),3);self.assertTrue(any('gone' in w and 'no component of WOOWTECH/test' in w for w in warnings))
    def test_release_components_input_must_be_a_json_array_of_ids(self):
        self.assertEqual(s.release_components('["one", "two"]'),['one','two']);self.assertEqual(s.release_components('[]'),[])
        for text in ['one','["one"','{"one": true}','"one"','[1]','[""]','null']:
            with self.subTest(text):
                with self.assertRaisesRegex(s.Blocked,'JSON array'):s.release_components(text)
    NOTES=('"1.1.0":\n  breaking:\n    - {change: port-removed, key: 8080/tcp, migration: Old news.}\n'
        '"1.2.0":\n  breaking:\n    - {change: option-removed, key: ssl_port, migration: Use the 443/tcp port mapping instead.}\n'
        '  accepted_vulnerabilities:\n    - {id: CVE-2026-1234, package: openssl, reason: Fixed upstream in 1.2.1.}\n')
    def test_release_notes_carry_the_declarations_since_the_last_release(self):
        gh=self.release_gh({'config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n','upgrade-notes.yaml':self.NOTES},
            listing=[{'tag_name':'v1.1.0'},{'tag_name':'v1.2.0-rc1','prerelease':True}])
        s.release(gh,self.single(),'WOOWTECH/test','a'*40,apply=True)
        (created,)=gh.created
        self.assertEqual(created['body'],'## 破壞性變更與遷移方式\n\n- `option-removed` `ssl_port`（1.2.0）：Use the 443/tcp port mapping instead.\n\n'
            '## 已接受的漏洞\n\n- CVE-2026-1234（openssl，1.2.0）：Fixed upstream in 1.2.1.\n')
        self.assertTrue(created['generate_release_notes'])
    def test_release_notes_of_a_multi_addon_repository_follow_each_addons_tags(self):
        gh=self.release_gh({'two/config.yaml':'name: Two\nslug: two\nversion: 1.2.0\n','two/upgrade-notes.yaml':self.NOTES},
            listing=[{'tag_name':'one-v1.1.5'},{'tag_name':'two-v1.0.0'}])
        components=[self.release_component('one','one'),self.release_component('two','two')]
        s.release(gh,{'providers':{'WOOWTECH/test':{'components':components}}},'WOOWTECH/test','a'*40,apply=True)
        self.assertEqual([c['tag_name'] for c in gh.created],['two-v1.2.0'])
        self.assertIn('Old news.',gh.created[0]['body']);self.assertIn('ssl_port',gh.created[0]['body'])
    def test_release_notes_read_every_page_of_releases(self):
        # Past 100 Releases the add-on's last stable Release can be on page 2; missing it would repeat old declarations.
        noise=[{'tag_name':f'other-v0.{i}'} for i in range(130)]
        gh=self.release_gh({'config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n','upgrade-notes.yaml':self.NOTES},
            listing=noise+[{'tag_name':'v1.1.0'}])
        s.release(gh,self.single(),'WOOWTECH/test','a'*40,apply=True)
        self.assertIn('ssl_port',gh.created[0]['body']);self.assertNotIn('Old news.',gh.created[0]['body'])
    def test_release_without_declarations_has_only_generated_notes(self):
        for name,files in [('no upgrade-notes.yaml',{}),('nothing for this version',{'upgrade-notes.yaml':'"1.1.0":\n  breaking: []\n'})]:
            with self.subTest(name):
                gh=self.release_gh({'config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n',**files},listing=[{'tag_name':'v1.0.0'}])
                s.release(gh,self.single(),'WOOWTECH/test','a'*40,apply=True)
                self.assertNotIn('body',gh.created[0]);self.assertTrue(gh.created[0]['generate_release_notes'])
    def test_a_version_not_newer_than_the_latest_release_is_blocked_with_or_without_notes(self):
        # Every Release becomes the latest (make_latest) and publish ships releases/latest: 1.2.0 after 1.3.0 is a downgrade.
        for name,files in [('no upgrade-notes.yaml',{}),('upgrade-notes.yaml',{'upgrade-notes.yaml':self.NOTES})]:
            with self.subTest(name):
                gh=self.release_gh({'config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n',**files},listing=[{'tag_name':'v1.3.0'},{'tag_name':'v1.1.0'}])
                report=s.release(gh,self.single(),'WOOWTECH/test','a'*40,apply=True)
                self.assertEqual(report[0]['state'],'blocked',report);self.assertIn('not newer than 1.3.0',report[0]['reason']);self.assertEqual(gh.created,[])
    def test_release_reads_the_version_as_supervisor_does(self):
        # The one reader (config_version): Supervisor reads an unquoted 1.10 as 1.1, so tagging either v1.1 or v1.10 is a guess.
        gh=self.release_gh({'config.yaml':'name: Test\nslug: test\nversion: 1.10\n'},listing=[{'tag_name':'v1.2'}])
        report=s.release(gh,self.single(),'WOOWTECH/test','a'*40,apply=True)
        self.assertEqual(report[0]['state'],'blocked',report);self.assertIn('quote it: version: "1.10"',report[0]['reason']);self.assertEqual(gh.created,[])
        gh=self.release_gh({'config.yaml':'name: Test\nslug: test\nversion: "1.10"\n'},listing=[{'tag_name':'v1.2'}])
        self.assertEqual(s.release(gh,self.single(),'WOOWTECH/test','a'*40,apply=True)[0]['tag'],'v1.10')
        gh=self.release_gh({'config.yaml':'name: Test\nslug: test\n'})
        self.assertEqual(s.release(gh,self.single(),'WOOWTECH/test','a'*40,apply=True)[0]['reason'],'config.yaml has no version')
    def test_a_tag_that_cannot_be_ordered_does_not_block_the_release(self):
        gh=self.release_gh({'config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n','upgrade-notes.yaml':self.NOTES},
            listing=[{'tag_name':'v1.2.0-foo'},{'tag_name':'nightly'},{'tag_name':'v9.0-test'},{'tag_name':'v1.1.0'}])
        report=s.release(gh,self.single(),'WOOWTECH/test','a'*40,apply=True)
        self.assertEqual(report[0]['state'],'released',report)
        self.assertIn('ssl_port',gh.created[0]['body']);self.assertNotIn('Old news.',gh.created[0]['body'])
    def test_release_reads_a_config_at_its_previous_path(self):
        # The Store PR comes first: until the move merges, default-branch commits have the config at previous_config,
        # with upgrade-notes.yaml beside it; after the move the registry path wins.
        registry={'providers':{'WOOWTECH/test':{'components':[self.release_component('test','addon',previous_config='old/config.yaml')]}}}
        for name,files,notes in [('before the move',{'old/config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n','old/upgrade-notes.yaml':self.NOTES},True),
                ('after the move',{'addon/config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n','old/config.yaml':'name: Test\nslug: test\nversion: 0.1.0\n'},False)]:
            with self.subTest(name):
                gh=self.release_gh(files,listing=[{'tag_name':'v1.1.0'}])
                report=s.release(gh,registry,'WOOWTECH/test','a'*40,apply=True)
                self.assertEqual(report[0],{'id':'test','state':'released','tag':'v1.2.0','version':'1.2.0'})
                self.assertEqual('ssl_port' in gh.created[0].get('body',''),notes)
    def test_locate_skips_a_missing_or_empty_config_like_config_at(self):
        # gh_raw.sh config_at falls back when the fetched file is empty ([ -s ]) as well as on 404; locate does the same,
        # and when no location has the config its error names every path.
        comp={'id':'t','source_path':'addon','config_file':'config.yaml','previous_config':'old/config.yaml'}
        class GH:
            def __init__(self,files):self.files=files
            def content(self,repo,path,ref):
                if path not in self.files:raise s.Blocked('GitHub '+repo+'/contents HTTP 404')
                return self.files[path]
        for files in ({'addon/config.yaml':b'','old/config.yaml':b'v: 1'},{'old/config.yaml':b'v: 1'}):
            with self.subTest(files):
                c,raw=s.locate(GH(files),'WOOWTECH/t',comp,'a'*40);self.assertEqual((c['source_path'],raw),('old',b'v: 1'))
        for files in ({},{'addon/config.yaml':b'','old/config.yaml':b''},{'addon/config.yaml':b''}):
            with self.subTest(files),self.assertRaisesRegex(s.Blocked,'^WOOWTECH/t has no addon/config.yaml or old/config.yaml at '+'a'*40):
                s.locate(GH(files),'WOOWTECH/t',comp,'a'*40)
        with self.assertRaisesRegex(s.Blocked,'^WOOWTECH/t has no addon/config.yaml at '):s.locate(GH({}),'WOOWTECH/t',dict(comp,previous_config=None),'a'*40)
    def test_malformed_upgrade_notes_block_the_release(self):
        gh=self.release_gh({'config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n','upgrade-notes.yaml':'1.2: {}\n'})
        report=s.release(gh,self.single(),'WOOWTECH/test','a'*40,apply=True)
        self.assertEqual(report[0]['state'],'blocked');self.assertIn('upgrade-notes.yaml',report[0]['reason']);self.assertEqual(gh.created,[])
    def test_release_dry_run_creates_nothing(self):
        gh=self.release_gh({'config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n'})
        report=s.release(gh,self.single(),'WOOWTECH/test','a'*40)
        self.assertEqual(report[0]['state'],'would-release');self.assertEqual(gh.created,[])
    def test_release_refuses_a_commit_off_the_default_branch(self):
        gh=self.release_gh({'config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n'},compare='diverged')
        with self.assertRaisesRegex(s.Blocked,'default branch'):s.release(gh,self.single(),'WOOWTECH/test','a'*40,apply=True)
        self.assertEqual(gh.created,[])
    def test_release_publishes_an_existing_tag_on_the_same_commit(self):
        # A maintainer-pushed tag (OpenDesign publishes its images from the tag run) gets its Release.
        for kind in ['commit','tag']:
            with self.subTest(kind):
                gh=self.release_gh({'config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n'},tags={'v1.2.0':(kind,'a'*40)})
                report=s.release(gh,self.single(),'WOOWTECH/test','a'*40,apply=True)
                self.assertEqual(report[0]['state'],'released');self.assertEqual([c['tag_name'] for c in gh.created],['v1.2.0'])
    def test_release_blocks_a_foreign_slug_or_a_tag_on_another_commit(self):
        for name,gh,reason in [('foreign slug',self.release_gh({'config.yaml':'name: Other\nslug: other\nversion: 1.2.0\n'}),'slug'),
                ('tag elsewhere',self.release_gh({'config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n'},tags={'v1.2.0':('commit','d'*40)}),'another commit'),
                ('annotated tag elsewhere',self.release_gh({'config.yaml':'name: Test\nslug: test\nversion: 1.2.0\n'},tags={'v1.2.0':('tag','d'*40)}),'another commit')]:
            with self.subTest(name):
                report=s.release(gh,self.single(),'WOOWTECH/test','a'*40,apply=True)
                self.assertEqual(report[0]['state'],'blocked');self.assertIn(reason,report[0]['reason']);self.assertEqual(gh.created,[])
    def test_release_workflow_reads_current_store_registry(self):
        # Source repos call it at @main after their own CI; it releases the caller's commit with the caller's token.
        path=pathlib.Path(__file__).resolve().parent.parent/'.github/workflows/woow-addon-release.yml'
        workflow=s.yaml.safe_load(path.read_text(encoding='utf-8'))
        self.assertIn('workflow_call',workflow.get('on',workflow.get(True)))
        (job,)=workflow['jobs'].values()
        self.assertEqual(job['permissions'],{'contents':'write'})
        steps=job['steps'];tooling=next(x for x in steps if x.get('with',{}).get('repository')=='WOOWTECH/Woow_HA_App_Store')
        self.assertEqual(tooling['with']['ref'],'main');self.assertIs(tooling['with']['persist-credentials'],False)
        commands='\n'.join(x.get('run','') for x in steps)
        self.assertIn('addon_sync.py release --registry '+tooling['with']['path']+'/.addon-sync/registry.json',commands)
        self.assertIn('--apply',commands)
        # Pipeline #91: `components` is optional, so callers that do not pass it release every component as before.
        inputs=workflow.get('on',workflow.get(True))['workflow_call']['inputs']
        self.assertEqual((inputs['components']['type'],inputs['components']['default']),('string',''))
        step=next(x for x in steps if 'addon_sync.py release' in x.get('run',''))
        self.assertEqual(step['env']['RELEASE_COMPONENTS'],'${{ inputs.components }}');self.assertIn('--components "$RELEASE_COMPONENTS"',step['run'])
        self.assertNotIn('secrets.',path.read_text(encoding='utf-8').replace('secrets.GITHUB_TOKEN',''))

    def test_every_provider_is_gated_by_branch_rules_or_exempt_with_a_reason(self):
        # ADR-0005: a gated provider's release is a merged PR that passed these checks; branch_rules.py checks them daily.
        registry=json.loads((pathlib.Path(__file__).resolve().parent/'registry.json').read_text(encoding='utf-8'))
        for repo,provider in registry['providers'].items():
            with self.subTest(repo):
                rules=provider['branch_rules']
                if 'exempt' in rules:
                    self.assertEqual(set(rules),{'exempt'});self.assertTrue(rules['exempt'].strip())
                else:
                    self.assertLessEqual({'required_checks'},set(rules));self.assertLessEqual(set(rules),{'required_checks','upgrade_comparison_pending'})
                    self.assertTrue(rules['required_checks']);self.assertTrue(all(isinstance(c,str) and c for c in rules['required_checks']))
                    self.assertTrue(provider['required_workflows'])

    def test_a_shipping_non_mirror_exempt_provider_without_required_workflows_is_flagged(self):
        def provider(exempt,workflows,*enabled):
            return {'branch_rules':{'exempt':exempt} if exempt else {'required_checks':['ci']},'required_workflows':workflows,
                    'components':[{'id':f'c{i}','enabled':on} for i,on in enumerate(enabled)]}
        self.assertTrue(ships_without_required_workflows(provider('upstream fork',[],True)))
        self.assertTrue(ships_without_required_workflows(provider('upstream fork',[],False,True)))
        # `enabled` defaults to true, as in addon_sync.publish.
        self.assertTrue(ships_without_required_workflows({'branch_rules':{'exempt':'upstream fork'},'required_workflows':[],'components':[{'id':'c'}]}))
        self.assertFalse(ships_without_required_workflows(provider('upstream fork',['.github/workflows/ci.yml'],True)))
        self.assertFalse(ships_without_required_workflows(provider('mirror: mirror-sync pushes the default branch',[],True)))
        self.assertFalse(ships_without_required_workflows(provider('retired: not published',[],False)))
        self.assertFalse(ships_without_required_workflows(provider(None,['.github/workflows/ci.yml'],True)))

    def test_no_registered_provider_ships_ungated(self):
        registry=json.loads((pathlib.Path(__file__).resolve().parent/'registry.json').read_text(encoding='utf-8'))
        for repo,provider in registry['providers'].items():
            with self.subTest(repo):self.assertFalse(ships_without_required_workflows(provider),'exempt, not a mirror, ships, and lists no required_workflows')

    def test_every_gated_provider_requires_the_upgrade_comparison_or_names_the_ticket_wiring_it(self):
        # Pipeline #89: each gated repository's ruleset requires the upgrade comparison; branch_rules.py fails when one drops it.
        # Its caller job lives in a workflow already in required_workflows (it passes at once on push), so addon_sync.ci_gate
        # keeps seeing that file's non-PR run and required_workflows needs no new entry.
        import branch_rules
        registry=json.loads((pathlib.Path(__file__).resolve().parent/'registry.json').read_text(encoding='utf-8'))
        for repo,provider in registry['providers'].items():
            rules=provider['branch_rules']
            if 'exempt' in rules:continue
            with self.subTest(repo):
                listed=branch_rules.UPGRADE_CHECK in rules['required_checks'];pending=rules.get('upgrade_comparison_pending')
                if pending is None:self.assertTrue(listed,'lists neither the check nor upgrade_comparison_pending')
                else:self.assertFalse(listed,'lists the check and upgrade_comparison_pending');self.assertRegex(pending,r'#\d+')


REPO='WOOWTECH/multi'
C1,C2,C3,HEAD='1'*40,'2'*40,'3'*40,'f'*40

def multi_archive(versions):
    """A source archive with an add-on directory per id in `versions` ({id: version})."""
    return archive({f'repo/{i}/config.yaml':f'name: {i}\nslug: {i}\nversion: {v}\narch: [amd64]\nimage: ghcr.io/example/{i}\n'.encode() for i,v in versions.items()})

def git(root,*args):
    return subprocess.run(['git','-C',str(root),'-c','user.name=t','-c','user.email=t@example.invalid',*args],check=True,capture_output=True,text=True).stdout.strip()

class StorePushRace(unittest.TestCase):
    """Pipeline #347: two serialized sync runs still race, because the queued run checks out the commit
    it was triggered on. A push rejected as 'fetch first' regenerates the Store on the new main and retries."""
    MSG='chore(addons): consume validated source notifications'
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.tmp=pathlib.Path(tmp.name)
        self.remote=self.tmp/'remote.git'
        subprocess.run(['git','init','-q','--bare','-b','main',str(self.remote)],check=True)
        # A force push would be refused, so a passing test also proves none was attempted.
        git(self.remote,'config','receive.denyNonFastForwards','true')
        seed=self.clone('seed');(seed/'addon').mkdir();(seed/'addon/a.txt').write_text('a 1\n');self.catalog(seed)
        git(seed,'add','-A');git(seed,'commit','-qm','seed');git(seed,'push','-q','origin','HEAD:main')
        # Shallow like the actions/checkout clone the workflow pushes from.
        self.local=self.clone('local',shallow=True);self.other=self.clone('other');self.sleeps=[]
    def clone(self,name,shallow=False):
        source=self.remote.as_uri() if shallow else str(self.remote)
        subprocess.run(['git','clone','-q',*(['--depth=1'] if shallow else []),source,str(self.tmp/name)],check=True,capture_output=True);return self.tmp/name
    @staticmethod
    def catalog(root):
        # Like catalog.json: one generated file (with a digest line) summarizing every addon directory.
        body=''.join(sorted(p.read_text() for p in (root/'addon').glob('*.txt')))
        (root/'catalog.json').write_text(json.dumps({'catalog_id':s.digest(body.encode()),'body':body},indent=2)+'\n')
    def sync(self,root,name,text):
        (root/'addon'/name).write_text(text);self.catalog(root)
    def other_pushes(self,name,text):
        git(self.other,'pull','-q','--ff-only','origin','main');self.sync(self.other,name,text)
        git(self.other,'add','-A');git(self.other,'commit','-qm',self.MSG);git(self.other,'push','-q','origin','HEAD:main')
        return git(self.other,'rev-parse','HEAD')
    def store_commit(self,regenerate,retries=3):
        out=io.StringIO()
        with contextlib.redirect_stdout(out):
            try:return mirror.store_commit(self.local,lambda:{'addon','catalog.json'},self.MSG,push=True,regenerate=regenerate,retries=retries,sleep=self.sleeps.append)
            finally:self.output=out.getvalue()
    def remote_main(self):return git(self.remote,'rev-parse','main')
    def remote_file(self,path):return git(self.remote,'show','main:'+path)

    def test_push_without_race_needs_no_retry(self):
        self.sync(self.local,'a.txt','a 2\n')
        self.assertTrue(self.store_commit(lambda:self.fail('no regeneration without a rejection')))
        self.assertEqual(self.remote_main(),git(self.local,'rev-parse','HEAD'));self.assertEqual(self.sleeps,[])
        self.assertNotIn('::warning',self.output)
    def test_rejected_push_regenerates_on_new_main_and_retries(self):
        self.sync(self.local,'a.txt','a 2\n')
        theirs=self.other_pushes('b.txt','b 1\n')
        self.assertTrue(self.store_commit(lambda:self.sync(self.local,'a.txt','a 2\n')))
        self.assertEqual(git(self.remote,'rev-parse','main^'),theirs)
        self.assertEqual(self.remote_file('addon/a.txt'),'a 2');self.assertEqual(self.remote_file('addon/b.txt'),'b 1')
        self.assertEqual(self.sleeps,[10]);self.assertIn('::warning title=Store push retry::',self.output)
        self.assertIn('1/3',self.output)
    def test_generated_catalog_is_recomputed_not_merged(self):
        # Both commits rewrite catalog.json (its digest line), so a plain rebase would conflict; regenerating
        # on the new main gives a catalog that covers both addons.
        self.sync(self.local,'a.txt','a 2\n');self.other_pushes('b.txt','b 1\n')
        self.store_commit(lambda:self.sync(self.local,'a.txt','a 2\n'))
        catalog=json.loads(self.remote_file('catalog.json'))
        self.assertEqual(catalog['body'],'a 2\nb 1\n');self.assertEqual(catalog['catalog_id'],s.digest(b'a 2\nb 1\n'))
    def test_nothing_left_to_push_when_the_other_run_already_synced(self):
        # The observed case: the earlier run already pushed the same notification.
        self.sync(self.local,'a.txt','a 2\n');theirs=self.other_pushes('a.txt','a 2\n')
        self.assertFalse(self.store_commit(lambda:self.sync(self.local,'a.txt','a 2\n')))
        self.assertEqual(self.remote_main(),theirs);self.assertEqual(git(self.local,'rev-parse','HEAD'),theirs)
    def test_failed_regeneration_fails_without_pushing(self):
        self.sync(self.local,'a.txt','a 2\n');theirs=self.other_pushes('b.txt','b 1\n')
        def regenerate():raise subprocess.CalledProcessError(1,['consume'])
        with self.assertRaises(subprocess.CalledProcessError):self.store_commit(regenerate)
        self.assertEqual(self.remote_main(),theirs)
    def test_retries_exhausted_fail_and_keep_the_other_commits(self):
        self.sync(self.local,'a.txt','a 2\n');pushed=[self.other_pushes('b.txt','b 1\n')]
        def regenerate():
            # Main moves again before every retry.
            pushed.append(self.other_pushes('b.txt','b %d\n'%(len(pushed)+1)));self.sync(self.local,'a.txt','a 2\n')
        with self.assertRaises(SystemExit) as e:self.store_commit(regenerate)
        self.assertEqual(e.exception.code,1)
        self.assertEqual(self.sleeps,[10,20,40]);self.assertEqual(self.output.count('::warning title=Store push retry::'),3)
        self.assertIn('::error',self.output);self.assertEqual(self.remote_main(),pushed[-1]);self.assertEqual(len(pushed),4)
    def test_other_push_errors_fail_without_retry(self):
        hook=self.remote/'hooks/pre-receive';hook.write_text('#!/bin/sh\necho denied by policy >&2\nexit 1\n');hook.chmod(0o755)
        before=self.remote_main();self.sync(self.local,'a.txt','a 2\n')
        with self.assertRaises(subprocess.CalledProcessError):self.store_commit(lambda:self.fail('not a race'))
        self.assertEqual(self.sleeps,[]);self.assertEqual(self.remote_main(),before)
    def test_without_retries_a_rejection_fails(self):
        self.sync(self.local,'a.txt','a 2\n');theirs=self.other_pushes('b.txt','b 1\n')
        with self.assertRaises(SystemExit):self.store_commit(lambda:self.fail('no retries'),retries=0)
        self.assertEqual(self.remote_main(),theirs);self.assertEqual(self.sleeps,[])
    def test_workflow_retries_the_store_push_by_rerunning_consume(self):
        path=pathlib.Path(__file__).resolve().parent.parent/'.github/workflows/sync-upstreams.yml'
        (job,)=s.yaml.safe_load(path.read_text(encoding='utf-8'))['jobs'].values()
        run=next(x for x in job['steps'] if x.get('name')=='Consume notifications and update Store')['run']
        consume='python3 .addon-sync/addon_sync.py consume --registry .addon-sync/registry.json --workspace . "${args[@]}"'
        self.assertIn(consume+'\n',run)
        self.assertIn('python3 .addon-sync/rebrand_sync.py store-commit --store . --push --retries 3 -- '+consume,run)
        self.assertNotIn('--force',run)
    def test_cli_splits_the_regenerate_command(self):
        a=mirror.parse_args(['store-commit','--store','.','--push','--retries','3','--','python3','x.py','consume','--only','y'])
        self.assertEqual((a.retries,a.regenerate),(3,['python3','x.py','consume','--only','y']))
        a=mirror.parse_args(['store-commit','--store','.','--push'])
        self.assertEqual((a.retries,a.regenerate),(0,[]))

class PerAddonRelease(unittest.TestCase):
    """#232: under ref_policy release each stable add-on ships from its own latest Release tag, not from the source's
    releases/latest commit; a prerelease-channel add-on still follows releases/latest."""
    def setUp(self):
        self.comps=[{'id':i,'source_path':i,'config_file':'config.yaml'} for i in ('a','b')]
    def gh(self,tags,latest,outbox=None,published=None,annotated=()):
        """tags {tag: commit}; `published` the Releases newest first (default: tags in reverse order); latest the tag of releases/latest."""
        class GH:
            def head(self,repo):return 'main',HEAD
            def content(self,repo,path,ref):return b'slug: x\n'
            def api(self,repo,path):
                if path=='releases/latest':return {'tag_name':latest} if isinstance(latest,str) else latest
                if path.startswith('releases?per_page=100'):return [{'tag_name':t} for t in (published or list(reversed(tags)))]
                if path.startswith('git/ref/tags/'):
                    tag=s.urllib.parse.unquote(path[len('git/ref/tags/'):])
                    if tag not in tags:raise s.Blocked('GitHub '+repo+' HTTP 404')
                    return {'object':{'type':'tag','sha':'t-'+tag} if tag in annotated else {'type':'commit','sha':tags[tag]}}
                if path.startswith('git/tags/t-'):return {'object':{'type':'commit','sha':tags[path[len('git/tags/t-'):]]}}
                if path.startswith('commits/'):return {'sha':tags[s.urllib.parse.unquote(path[len('commits/'):])]}
                if '/runs' in path:return {'workflow_runs':[]}
                raise AssertionError(path)
            def outbox(self,repo):return json.loads(json.dumps(outbox or {'schema':1,'repository':repo,'components':{}}))
            def fingerprint(self,repo,sha,*args,**kwargs):return 'fp-'+sha
        return GH()
    def publish(self,gh,archives,comps=None):
        registry={'providers':{REPO:{'ref_policy':'release','components':comps or self.comps}}}
        with patch.object(s,'source_archive',side_effect=lambda repo,sha:archives[sha]),patch.object(s,'image_ready',return_value={'digest':'sha256:'+'a'*64}):
            return s.publish(gh,registry,REPO)
    def shipped(self,outbox,cid):
        e=outbox['components'].get(cid);return e and (e['version'],e['source_sha'])
    def test_an_add_on_without_its_own_tag_keeps_its_previous_entry(self):
        archives={C1:multi_archive({'a':'1.0.0','b':'1.0.0'}),C2:multi_archive({'a':'1.1.0','b':'1.1.0'})}
        previous={'id':'a','version':'1.0.0','repository':REPO,'source_sha':C1,'context_fingerprint':'fp-'+C1,'archive_sha256':s.digest(archives[C1])}
        gh=self.gh({'a-v1.0.0':C1,'b-v1.0.0':C1,'b-v1.1.0':C2},'b-v1.1.0',{'schema':1,'repository':REPO,'components':{'a':previous}})
        report,outbox=self.publish(gh,archives)
        self.assertEqual(report,[{'id':'a','state':'unchanged'},{'id':'b','state':'ready','version':'1.1.0'}])
        self.assertEqual(outbox['components']['a'],previous);self.assertEqual(self.shipped(outbox,'b'),('1.1.0',C2))
    def test_each_add_on_ships_from_its_own_tag_commit(self):
        archives={C2:multi_archive({'a':'1.1.0','b':'1.0.0'}),C3:multi_archive({'a':'1.1.0','b':'1.1.0'})}
        report,outbox=self.publish(self.gh({'a-v1.1.0':C2,'b-v1.1.0':C3},'b-v1.1.0'),archives)
        self.assertEqual([r['state'] for r in report],['ready','ready'])
        self.assertEqual((self.shipped(outbox,'a'),self.shipped(outbox,'b')),(('1.1.0',C2),('1.1.0',C3)))
    def test_an_add_on_never_released_gets_no_entry(self):
        archives={C2:multi_archive({'a':'1.0.0','b':'1.0.0'})}
        report,outbox=self.publish(self.gh({'b-v1.0.0':C2},'b-v1.0.0'),archives)
        self.assertEqual(report[0]['state'],'waiting');self.assertIn('a-v',report[0]['reason']);self.assertIn('own',report[0]['reason'])
        self.assertNotIn('a',outbox['components']);self.assertEqual(self.shipped(outbox,'b'),('1.0.0',C2))
    def test_the_latest_version_wins_not_releases_latest_or_publication_order(self):
        # A's newest tag is not releases/latest (B's is), and an older A version was published after it.
        archives={C1:multi_archive({'a':'1.2.0','b':'1.0.0'}),C2:multi_archive({'a':'1.1.5','b':'1.0.0'}),C3:multi_archive({'a':'1.1.5','b':'1.1.0'})}
        tags={'a-v1.2.0':C1,'a-v1.1.5':C2,'b-v1.1.0':C3}
        report,outbox=self.publish(self.gh(tags,'b-v1.1.0',published=['b-v1.1.0','a-v1.1.5','a-v1.2.0','a-vnightly']),archives)
        self.assertEqual(self.shipped(outbox,'a'),('1.2.0',C1));self.assertEqual(self.shipped(outbox,'b'),('1.1.0',C3))
    def test_a_single_add_on_source_ships_its_latest_v_tag(self):
        comps=[{'id':'a','source_path':'a','config_file':'config.yaml'}]
        archives={C1:multi_archive({'a':'1.0.0'}),C2:multi_archive({'a':'1.1.0'})}
        report,outbox=self.publish(self.gh({'v1.0.0':C1,'v1.1.0':C2},'v1.1.0',annotated=('v1.1.0',)),archives,comps)
        self.assertEqual(report,[{'id':'a','state':'ready','version':'1.1.0'}]);self.assertEqual(self.shipped(outbox,'a'),('1.1.0',C2))
    def test_a_prerelease_channel_add_on_follows_releases_latest(self):
        comps=self.comps+[{'id':'c','source_path':'c','config_file':'config.yaml','channel':'prerelease'}]
        archives={C1:multi_archive({'a':'1.0.0','b':'1.0.0','c':'2.0.0b1'}),C3:multi_archive({'a':'1.0.0','b':'1.1.0','c':'2.0.0b2'})}
        report,outbox=self.publish(self.gh({'a-v1.0.0':C1,'b-v1.1.0':C3},'b-v1.1.0'),archives,comps)
        self.assertEqual([self.shipped(outbox,i) for i in 'abc'],[('1.0.0',C1),('1.1.0',C3),('2.0.0b2',C3)])
    def test_a_prerelease_releases_latest_blocks_only_the_prerelease_channel(self):
        comps=self.comps+[{'id':'c','source_path':'c','config_file':'config.yaml','channel':'prerelease'}]
        archives={C1:multi_archive({'a':'1.0.0','b':'1.0.0','c':'2.0.0b1'})}
        report,outbox=self.publish(self.gh({'a-v1.0.0':C1,'b-v1.0.0':C1},{'tag_name':'c-v2.0.0b1','prerelease':True}),archives,comps)
        self.assertEqual([r['state'] for r in report],['ready','ready','blocked']);self.assertEqual(report[2]['reason'],'No stable release')

if __name__=='__main__':unittest.main()
