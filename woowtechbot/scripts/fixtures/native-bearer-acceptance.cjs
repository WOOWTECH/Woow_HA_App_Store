const http = require('node:http');
const assert = require('node:assert/strict');
const {writeFileSync} = require('node:fs');
const {setTimeout: delay} = require('node:timers/promises');
const report = {version:'0.1.7-rc.28',scope:'Actual release image, network-none disposable data, synthetic provider; no phone or production pairing',checks:{},observations:{},nativePhoneTested:false};
const nativeCandidate=process.env.NATIVE_PUSH_CANDIDATE==='1';
if(nativeCandidate){report.version='rc.28 + unreleased native push candidate';report.scope='rc.28 release image with rebuilt server index mounted read-only; network-none synthetic data/provider';}
let phase='startup', token='', modelCalls=0;
const streams=[];
async function api(owner,method,path,body,extra={}) {
  const r=await fetch(`http://127.0.0.1:${owner?8799:8080}${path}`,{method,headers:{'content-type':'application/json',...(!owner&&token?{authorization:'Bearer '+token}:{}),...extra},...(body===undefined?{}:{body:JSON.stringify(body)}),signal:AbortSignal.timeout(12000)});
  return {status:r.status,body:await r.json().catch(()=>null)};
}
function check(name,condition){report.checks[name]=Boolean(condition);assert(condition,name);}
async function good(owner,method,path,body,extra){const r=await api(owner,method,path,body,extra);assert(r.status>=200&&r.status<300,phase+'_http_'+r.status);return r.body;}
async function until(fn,ms=30000){const end=Date.now()+ms;while(Date.now()<end){if(await fn())return;await delay(100);}throw Error(phase+'_timeout');}
async function stream(cursor) {
  const controller=new AbortController();
  const r=await fetch('http://127.0.0.1:8080/api/events?screens=off&frames=thread',{headers:{authorization:'Bearer '+token,accept:'text/event-stream',...(cursor?{'last-event-id':cursor}:{})},signal:controller.signal});
  check(cursor?'replay_http_200':'sse_http_200',r.status===200);
  check('sse_content_type',r.headers.get('content-type')?.includes('text/event-stream'));
  const state={controller,frames:[],ids:[]};streams.push(state);
  state.done=(async()=>{let pending='';const dec=new TextDecoder();try{for await(const chunk of r.body){pending+=dec.decode(chunk,{stream:true});let pos;while((pos=pending.indexOf('\n\n'))>=0){const packet=pending.slice(0,pos);pending=pending.slice(pos+2);const data=packet.split('\n').filter(s=>s.startsWith('data:')).map(s=>s.slice(5).trimStart()).join('\n');if(data)state.frames.push(JSON.parse(data));const id=packet.split('\n').find(s=>s.startsWith('id:'));if(id)state.ids.push(id.slice(3).trim());}}}catch(e){if(!controller.signal.aborted)state.error=e.name;}})();
  await until(()=>state.frames.some(x=>x.kind==='hello'));
  return state;
}
const provider=http.createServer(async(req,res)=>{
  let raw='';for await(const part of req)raw+=part;
  res.setHeader('content-type','application/json');
  if(req.url==='/v1/models')return res.end(JSON.stringify({data:[{id:'fixture-chat-model',object:'model'}]}));
  if(req.url==='/v1/chat/completions'){
    modelCalls++;
    const body=JSON.parse(raw||'{}'), content='ISOLATED_NATIVE_BEARER_REPLY';
    if(body.stream){res.setHeader('content-type','text/event-stream');for(const [delta,finish_reason] of [[{role:'assistant',content},null],[{},'stop']])res.write('data: '+JSON.stringify({id:'fixture',object:'chat.completion.chunk',choices:[{index:0,delta,finish_reason}]})+'\n\n');return res.end('data: [DONE]\n\n');}
    return res.end(JSON.stringify({choices:[{message:{role:'assistant',content},finish_reason:'stop'}]}));
  }
  res.statusCode=404;res.end('{}');
});
(async()=>{try{
  await new Promise(r=>provider.listen(8092,'127.0.0.1',r));
  await until(async()=>{try{return (await api(true,'GET','/api/health')).status===200}catch{return false}},45000);
  phase='unauth';check('unpaired_bots_denied',[401,403].includes((await api(false,'GET','/api/bots')).status));
  phase='synthetic_pending';
  const before=(await good(true,'GET','/api/auth/sessions')).sessions.map(s=>s.id).sort();
  const invitation=await good(true,'POST','/api/auth/pairing',{scopes:['admin','client'],label:'Isolated native contract',ttlMs:60000,tokenTtlMs:60000});
  // No real App is involved: this verifies the evidence primitives, not UI cancellation.
  await delay(200);
  const pending=await good(true,'GET','/api/auth/pairing');
  const after=(await good(true,'GET','/api/auth/sessions')).sessions.map(s=>s.id).sort();
  check('pending_probe_does_not_redeem',pending.pairings.some(p=>p.id===invitation.id));
  check('no_exchange_session_set_unchanged',JSON.stringify(before)===JSON.stringify(after));
  phase='exchange';const paired=await good(false,'POST','/api/auth/pair',{code:invitation.code,label:'Synthetic native'});
  token=paired.token;
  check('pair_returns_bearer_and_session',typeof token==='string'&&token.startsWith('omb_sess_')&&typeof paired.session?.id==='string');
  check('used_pair_no_longer_pending',!(await good(true,'GET','/api/auth/pairing')).pairings.some(p=>p.id===invitation.id));
  check('used_pair_rejected',(await api(false,'POST','/api/auth/pair',{code:invitation.code})).status===401);
  phase='session';const session=await good(false,'GET','/api/auth/session');
  report.observations.sessionVia=session.via??session.auth?.via??null;
  report.observations.pushAdvertisedAuth=session.woowtechAndroidPush?.auth??null;
  report.observations.pushAdvertisedPath=session.woowtechAndroidPush?.devicePath??null;
  check('bearer_session_accepted',session.authenticated===true||session.session?.id===paired.session.id||session.id===paired.session.id);
  phase='provider_config';await good(true,'PATCH','/api/config',{openaiCompat:{key:'synthetic-fixture-key',url:'http://127.0.0.1:8092/v1',model:'fixture-chat-model'}});
  await good(true,'POST','/api/instances/openaiCompat/refresh-models',{});
  phase='create_bot';const {bot}=await good(true,'POST','/api/bots',{name:'Native API isolated fixture'});
  await good(true,'PATCH',`/api/bots/${bot.id}`,{modelSelection:{instanceId:'openaiCompat',model:'fixture-chat-model'},browser:false,computer:'off'});
  phase='bots';const listed=await good(false,'GET','/api/bots?messages=0');
  check('bearer_bots_200',listed.bots.some(b=>b.id===bot.id));
  phase='events';const live=await stream();const initialCursor=live.frames.find(x=>x.kind==='hello').cursor;
  phase='message';const posted=await api(false,'POST',`/api/bots/${bot.id}/messages`,{text:'Native bearer synthetic acceptance',threadId:bot.threadId});
  report.observations.messagePostStatus=posted.status;
  check('bearer_message_post_202',posted.status===202);
  phase='reply';let history;
  await until(async()=>{history=await good(false,'GET',`/api/threads/${bot.threadId}/messages?limit=100`);return history.messages?.some(m=>JSON.stringify(m).includes('ISOLATED_NATIVE_BEARER_REPLY'));},45000);
  check('bearer_history_has_synthetic_reply',true);
  check('local_provider_called',modelCalls>0);
  await until(()=>live.frames.some(f=>JSON.stringify(f).includes('ISOLATED_NATIVE_BEARER_REPLY')));
  check('sse_delivers_synthetic_reply',true);
  report.observations.sseKinds=[...new Set(live.frames.map(f=>f.kind))];
  live.controller.abort();await live.done;
  phase='replay';const replay=await stream(initialCursor);
  check('sse_last_event_id_resumed',replay.frames.find(x=>x.kind==='hello').resumed===true);
  await until(()=>replay.frames.some(f=>JSON.stringify(f).includes('ISOLATED_NATIVE_BEARER_REPLY')));
  check('sse_replay_delivers_reply',true);replay.controller.abort();await replay.done;
  phase='push';const push=await api(false,'GET','/api/woowtech/android-push/device',undefined,{'x-woowtech-session-id':paired.session.id,origin:'http://127.0.0.1:8080'});
  report.observations.pushBearerStatus=push.status;report.observations.pushBearerError=push.body?.code;
  check('push_bearer_rejected_403',push.status===403&&push.body?.code==='android_push_forbidden');
  if(nativeCandidate){
    check('native_contract_advertised',session.woowtechAndroidPush?.nativeContractVersion===1&&session.woowtechAndroidPush?.nativeAuth==='bearer');
    const headers={'x-woowtech-session-id':paired.session.id,'x-woowtech-environment-id':session.environmentId};
    const path=session.woowtechAndroidPush.nativeDevicePath;
    const state=await api(false,'GET',path,undefined,headers);
    check('native_bearer_device_get_200',state.status===200&&state.body?.state==='absent');
    const rejected=await api(false,'GET',path,undefined,{...headers,'x-woowtech-environment-id':'wrong-server'});
    check('native_wrong_environment_409',rejected.status===409&&rejected.body?.code==='environment_changed');
    const disabled=await api(false,'PUT',path,{v:1,platform:'fcm',serviceId:'11111111-1111-4111-8111-111111111111',token:'synthetic-native-fcm-token-only'},headers);
    check('native_disabled_relay_503',disabled.status===503&&disabled.body?.code==='push_not_ready');
  }
  phase='logout';await good(false,'POST','/api/auth/logout',{});
  check('logged_out_bearer_rejected',[401,403].includes((await api(false,'GET','/api/bots')).status));
  report.complete=true;
}catch(e){report.complete=false;report.error={phase,name:e.name,message:/^[a-z0-9_]+$/i.test(e.message)?e.message:'assertion_or_transport_failure'};process.exitCode=1;}
finally{for(const s of streams)s.controller.abort();provider.closeAllConnections();await new Promise(r=>provider.close(r));report.finishedAt=new Date().toISOString();writeFileSync('/results/native-bearer.json',JSON.stringify(report,null,2)+'\n',{mode:0o600});console.log(JSON.stringify(report));}})();
