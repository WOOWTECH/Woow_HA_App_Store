"""Tests for the upgrade gate issues of a Mirror source (release-gating #287): one issue per add-on version that failed
or is held (暫緩) in sha mode, in the source repository, closed by a stable Release of that version or newer or when the
hold is lifted."""
import base64,contextlib,io,json,pathlib,sys,tempfile,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
import addon_sync as s
import gate_issues as g

REPO='WOOWTECH/mirror'
SHA='a'*40
RUN='https://github.com/WOOWTECH/mirror/actions/runs/1'

def registry(*ids):
    comps=[{'id':i,'source_path':i,'config_file':'config.yaml','store_path':i} for i in ids]
    return {'providers':{REPO:{'ref_policy':'release','default_branch':'main','components':comps}}}

class FakeGitHub(s.GitHub):
    """A source repository behind addon_sync.GitHub's api(): Releases, config files at a commit, issues and labels."""
    def __init__(self,versions,releases=(),issues=()):
        self.versions=dict(versions);self.releases=[dict(r) for r in releases];self.issues=[dict(i) for i in issues];self.writes=[];self.label=False
    def api(self,repo,path,data=None,method=None):
        assert repo==REPO,repo
        if method is None:
            if path.startswith('releases'):return self.releases if '&page=' not in path else []
            if path.startswith('contents/'):
                cid=path[len('contents/'):].split('/')[0]
                if cid not in self.versions:raise s.Blocked(f'GitHub {repo}/{path} HTTP 404')
                return {'encoding':'base64','content':base64.b64encode(f'version: "{self.versions[cid]}"\n'.encode()).decode()}
            if path.startswith('issues?'):
                assert 'state=all' in path and f'labels={g.LABEL}' in path,path
                page=int(path.rsplit('page=',1)[1])
                return [i for i in self.issues if g.LABEL in i.get('labels',[])][(page-1)*100:page*100]
            raise AssertionError(path)
        self.writes.append((method,path,data))
        if path=='labels':
            # GitHub answers 422 when the label exists.
            if self.label:raise s.Blocked(f'GitHub {repo}/labels HTTP 422')
            self.label=True;return {}
        if path=='issues':
            self.issues.append(dict(data,number=len(self.issues)+1,state='open'));return self.issues[-1]
        n=int(path.split('/')[1]);issue=next(i for i in self.issues if i['number']==n)
        if path.endswith('/comments'):return {}
        issue.update(data);return issue

def release(tag,**kw):return {'tag_name':tag,'draft':False,'prerelease':False,**kw}

def sync(gh,verdicts,ids=('a',)):
    return g.sync(gh,registry(*ids),REPO,SHA,verdicts,RUN)

class FailedVersion(unittest.TestCase):
    def test_a_failed_version_opens_one_issue_in_the_source(self):
        gh=FakeGitHub({'a':'1.3.0'},[release('v1.2.0')])
        self.assertEqual(sync(gh,[{'id':'a','verdict':'failed','failed_in':['categories 1/4']}]),[('open','a','1.3.0',None)])
        issue=gh.issues[-1]
        self.assertEqual(issue['title'],'Upgrade comparison failed: a 1.3.0')
        self.assertEqual(issue['labels'],[g.LABEL])
        for text in ('**a**','1.3.0','categories 1/4',RUN,SHA,'v1.2.0'):self.assertIn(text,issue['body'])

    def test_the_same_version_failing_again_opens_no_second_issue(self):
        gh=FakeGitHub({'a':'1.3.0'},[release('v1.2.0')])
        sync(gh,[{'id':'a','verdict':'failed','failed_in':['categories 1/4']}])
        writes=len(gh.writes)
        self.assertEqual(sync(gh,[{'id':'a','verdict':'failed','failed_in':['categories 2/3']}]),[('unchanged','a','1.3.0',1)])
        self.assertEqual(len(gh.issues),1);self.assertEqual(len(gh.writes),writes)

    def test_a_release_of_that_version_or_newer_closes_it(self):
        gh=FakeGitHub({'a':'1.3.0','b':'2.0'},[release('a-v1.2.0'),release('b-v1.0')])
        sync(gh,[{'id':'a','verdict':'failed'},{'id':'b','verdict':'failed'}],ids='ab')
        # A prerelease, a draft or another add-on's tag does not count; no verdicts (the comparison did not run) still closes.
        gh.releases+=[release('a-v1.3.0',prerelease=True),release('a-v1.4',draft=True),release('b-v1.3.0')]
        self.assertEqual(g.sync(gh,registry('a','b'),REPO,SHA,None,RUN),[])
        gh.releases.append(release('a-v1.3.1'))
        self.assertEqual(g.sync(gh,registry('a','b'),REPO,SHA,None,RUN),[('close','a','1.3.0',1)])
        self.assertEqual(gh.issues[0]['state'],'closed');self.assertEqual(gh.issues[0]['state_reason'],'completed')
        self.assertIn(('POST','issues/1/comments',{'body':'Release a-v1.3.1 (version 1.3.1, not lower than 1.3.0) exists. Closing.'}),gh.writes)
        self.assertEqual(gh.issues[1]['state'],'open')
        self.assertEqual(g.sync(gh,registry('a','b'),REPO,SHA,None,RUN),[])

class HeldVersion(unittest.TestCase):
    def test_held_opens_and_a_lifted_hold_closes(self):
        gh=FakeGitHub({'a':'9.3.0'},[release('v9.2.0')])
        self.assertEqual(sync(gh,[{'id':'a','verdict':'held','held_by':'ceiling'}]),[('open','a','9.3.0',None)])
        self.assertEqual(gh.issues[0]['title'],'Held (暫緩): a 9.3.0');self.assertIn('version ceiling',gh.issues[0]['body'])
        self.assertEqual(sync(gh,[{'id':'a','verdict':'held','held_by':'ceiling'}]),[('unchanged','a','9.3.0',1)])
        # The ceiling is raised: the next run passes it (its Release comes after this job, or failed).
        self.assertEqual(sync(gh,[{'id':'a','verdict':'passed'}]),[('close','a','9.3.0',1)])
        self.assertEqual(gh.issues[0]['state'],'closed')
        self.assertIn(('POST','issues/1/comments',{'body':'The hold is lifted: this run (https://github.com/WOOWTECH/mirror/actions/runs/1) gives a 9.3.0 the verdict passed. Closing.'}),gh.writes)
    def test_a_run_that_does_not_judge_the_add_on_leaves_a_held_issue_open(self):
        gh=FakeGitHub({'a':'9.3.0','b':'1.0'},[release('a-v9.2.0'),release('b-v0.9')])
        sync(gh,[{'id':'a','verdict':'held','held_by':'core'}],ids='ab')
        self.assertIn('Core requirement',gh.issues[0]['body'])
        self.assertEqual(sync(gh,None,ids='ab'),[]);self.assertEqual(sync(gh,[{'id':'b','verdict':'passed'}],ids='ab'),[])
    def test_held_again_after_the_hold_was_lifted_reopens_the_same_issue(self):
        gh=FakeGitHub({'a':'9.3.0'},[release('v9.2.0')])
        sync(gh,[{'id':'a','verdict':'held','held_by':'core'}]);sync(gh,[{'id':'a','verdict':'passed'}])
        self.assertEqual(sync(gh,[{'id':'a','verdict':'held','held_by':'core'}]),[('reopen','a','9.3.0',1)])
        self.assertEqual((len(gh.issues),gh.issues[0]['state']),(1,'open'))
    def test_a_held_version_that_then_fails_keeps_its_issue_and_says_so(self):
        gh=FakeGitHub({'a':'9.3.0'},[release('v9.2.0')])
        sync(gh,[{'id':'a','verdict':'held','held_by':'core'}])
        self.assertEqual(sync(gh,[{'id':'a','verdict':'failed','failed_in':['categories 2/3']}]),[('update','a','9.3.0',1)])
        issue=gh.issues[0]
        self.assertEqual((issue['state'],issue['title']),('open','Upgrade comparison failed: a 9.3.0'));self.assertIn('categories 2/3',issue['body'])
        self.assertEqual(sync(gh,[{'id':'a','verdict':'failed','failed_in':['categories 2/3']}]),[('unchanged','a','9.3.0',1)])
    def test_a_newer_held_version_closes_the_older_held_issue(self):
        gh=FakeGitHub({'a':'9.3.0'},[release('v9.2.0')])
        sync(gh,[{'id':'a','verdict':'held','held_by':'ceiling'}]);gh.versions['a']='9.4.0'
        self.assertEqual(sync(gh,[{'id':'a','verdict':'held','held_by':'ceiling'}]),[('close','a','9.3.0',1),('open','a','9.4.0',None)])

class Inputs(unittest.TestCase):
    def test_an_upstream_version_that_is_not_a_plain_version_writes_nothing(self):
        gh=FakeGitHub({'a':'1.0 [x](https://e.example)'},[release('v0.9')])
        with self.assertRaisesRegex(ValueError,'not a plain version string'):sync(gh,[{'id':'a','verdict':'failed'}])
        self.assertEqual(gh.writes,[])
    def test_ids_the_registry_does_not_release_are_ignored(self):
        gh=FakeGitHub({'a':'1.0'},[release('v0.9')])
        self.assertEqual(sync(gh,[{'id':'zz','verdict':'failed'},'junk']),[]);self.assertEqual(gh.writes,[])
    def test_dry_run_writes_nothing(self):
        gh=FakeGitHub({'a':'1.0'},[release('v0.9')])
        self.assertEqual(g.sync(gh,registry('a'),REPO,SHA,[{'id':'a','verdict':'failed'}],RUN,dry_run=True),[('open','a','1.0',None)])
        self.assertEqual(gh.writes,[])

class Command(unittest.TestCase):
    def run_main(self,gh,verdicts):
        with tempfile.TemporaryDirectory() as tmp:
            reg=pathlib.Path(tmp)/'registry.json';reg.write_text(json.dumps(registry('a')))
            out=io.StringIO()
            with contextlib.redirect_stdout(out):
                code=g.main(['--registry',str(reg),'--repo',REPO,'--sha',SHA,'--verdicts',verdicts,'--run-url',RUN],gh=gh)
            return code,out.getvalue()
    def test_the_workflow_input_is_the_verdicts_json_or_empty(self):
        gh=FakeGitHub({'a':'1.0'},[release('v0.9')])
        code,out=self.run_main(gh,json.dumps([{'id':'a','verdict':'failed'}]))
        self.assertEqual(code,0);self.assertIn('open issue for a 1.0',out)
        gh.releases.append(release('v1.0'))
        code,out=self.run_main(gh,'');self.assertEqual(code,0);self.assertIn('close issue for a 1.0 (#1)',out)
    def test_unreadable_verdicts_fail_without_writing(self):
        gh=FakeGitHub({'a':'1.0'},[release('v0.9')])
        code,out=self.run_main(gh,'{not json');self.assertEqual(code,1);self.assertIn('::error',out);self.assertEqual(gh.writes,[])

STORE=pathlib.Path(__file__).resolve().parent.parent
WF=STORE/'.github/workflows/woow-addon-gate-issues.yml'

@unittest.skipUnless(WF.is_file(),'needs the Store workflows (sparse checkout of .addon-sync)')
class ReusableWorkflow(unittest.TestCase):
    """woow-addon-gate-issues.yml, which each Mirror source's mirror-sync calls after its upgrade comparison and Release."""
    def setUp(self):self.text=WF.read_text(encoding='utf-8');self.wf=s.yaml.safe_load(self.text)
    def test_it_writes_issues_with_the_callers_token_and_holds_no_secret(self):
        # The source repositories are public: nothing here may hold a credential, least of all one that writes the
        # private version_control repository (ADR-0006); its linked record is written from .170.
        on=self.wf.get('on',self.wf.get(True))['workflow_call']
        self.assertNotIn('secrets',on);self.assertNotIn('secrets.',self.text)
        (job,)=self.wf['jobs'].values()
        self.assertEqual(job['permissions'],{'contents':'read','issues':'write'})
        step=next(x for x in job['steps'] if 'gate_issues.py' in x.get('run',''))
        self.assertEqual(step['env']['GITHUB_TOKEN'],'${{ github.token }}')
        # Caller text reaches the shell only through the environment.
        self.assertEqual((step['env']['VERDICTS'],step['env']['SHA']),('${{ inputs.verdicts }}','${{ inputs.sha }}'))
        self.assertNotIn('${{',step['run'])
        for flag in ('--verdicts "${VERDICTS}"','--sha "${SHA}"','--registry tooling/.addon-sync/registry.json','--run-url "${RUN_URL}"'):self.assertIn(flag,step['run'])
    def test_inputs_and_tooling(self):
        inputs=self.wf.get('on',self.wf.get(True))['workflow_call']['inputs']
        self.assertTrue(inputs['sha']['required']);self.assertEqual(inputs['verdicts']['default'],'');self.assertEqual(inputs['tooling_ref']['default'],'main')
        (job,)=self.wf['jobs'].values()
        tooling=next(x for x in job['steps'] if x.get('with',{}).get('repository')=='WOOWTECH/Woow_HA_App_Store')
        self.assertEqual((tooling['with']['ref'],tooling['with']['persist-credentials']),('${{ inputs.tooling_ref }}',False))
        for x in job['steps']:
            if 'uses' in x:self.assertRegex(x['uses'],r'@[0-9a-f]{40}$')
    def test_store_ci_runs_these_tests(self):
        ci=s.yaml.safe_load((STORE/'.github/workflows/test-addon-sync.yml').read_text(encoding='utf-8'))
        self.assertIn('python3 .addon-sync/test_gate_issues.py -v',[x.get('run') for x in ci['jobs']['test']['steps']])

if __name__=='__main__':unittest.main()
