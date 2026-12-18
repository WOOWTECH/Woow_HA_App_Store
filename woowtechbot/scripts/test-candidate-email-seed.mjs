import assert from 'node:assert/strict';
import fs from 'node:fs';
import {setTimeout} from 'node:timers/promises';
const phase=process.argv[2];
const base='http://127.0.0.1:8799';
let ready=false;
for(let n=0;n<120;n++){try{ready=(await fetch(base+'/api/health')).ok}catch{}if(ready)break;await setTimeout(250)}
assert(ready,'startup failed');
const config=await(await fetch(base+'/api/config')).json();
const expected=phase==='initial'?['seed@example.test']:phase==='changed-option'?['changed@example.test']:[];
assert.deepEqual(config.signIn.admins,expected);
assert.equal(fs.statSync('/data/.openmausbot/.admin-email-seeded').uid,1001);
assert.equal(fs.statSync('/data/.openmausbot/.admin-email-seeded').mode & 0o777,0o600);
if(phase!=='cold-restore') {
 const admins=phase==='initial'?['changed@example.test']:[];
 const r=await fetch(base+'/api/config',{method:'PATCH',headers:{'content-type':'application/json'},body:JSON.stringify({signIn:{admins,members:[]}})});
 assert.equal(r.status,200,'app must permit signIn editing, not env-pinned');
}
console.log(JSON.stringify({phase,passed:true,actual_app_config:true,marker_preserved:true,mail_sent:false}));
