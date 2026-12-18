const {execFileSync}=require('node:child_process');
const fs=require('node:fs'),path=require('node:path');
const entries=[['wav','audio/wav','pcm_s16le'],['mp3','audio/mpeg','libmp3lame'],['m4a','audio/mp4','aac'],['ogg','audio/ogg','libopus'],['flac','audio/flac','flac'],['aac','audio/aac','aac'],['opus','audio/opus','libopus']];
function completeAudioReport(result) {
 if(result.error || !result.formats || Object.keys(result.formats).length!==entries.length)return false;
 return entries.every(([ext,mime])=>{
  const r=result.formats[ext];
  return r?.uploadStatus===201&&r.downloadStatus===200&&r.mime===mime&&r.noStore===true&&r.exactBytes===true&&r.rangeStatus===206&&r.rangeExact===true&&r.unauthDenied===true&&r.deleteStatus===200;
 });
}
module.exports={completeAudioReport};
if(require.main===module){
const report={scope:'Isolated rc.28 audio upload/download/range; no phone',formats:{},productionPairingCreated:false};
let token='';
async function api(owner,route,method='GET',body,headers={}){return fetch('http://127.0.0.1:'+(owner?8799:8080)+route,{method,headers:{...(token&&!owner?{authorization:'Bearer '+token}:{}),...headers},...(body===undefined?{}:{body}),signal:AbortSignal.timeout(15000)});}
(async()=>{try{
 for(let i=0;i<120;i++){try{if((await api(true,'/api/health')).ok)break;}catch{}await new Promise(r=>setTimeout(r,250));}
 const p=await (await api(true,'/api/auth/pairing','POST',JSON.stringify({scopes:['client'],ttlMs:60000}),{'content-type':'application/json'})).json();
 const paired=await (await api(false,'/api/auth/pair','POST',JSON.stringify({code:p.code}),{'content-type':'application/json'})).json();token=paired.token;if(!token)throw Error('pair_failed');
 for(const [ext,mime,codec] of entries){
  const file='/tmp/fixture.'+ext;execFileSync('/opt/omb-tools/bin/ffmpeg',['-nostdin','-v','error','-f','lavfi','-i','sine=frequency=440:duration=1','-c:a',codec,file],{stdio:['ignore','ignore','pipe']});
  const bytes=fs.readFileSync(file),r=await api(false,'/api/files?name='+encodeURIComponent('中文音訊.'+ext),'POST',bytes,{'content-type':mime});
  const body=await r.json();const row=report.formats[ext]={uploadStatus:r.status};
  if(r.status!==201)continue;
  const route='/api/attachments/'+path.basename(body.path),download=await api(false,route),returned=Buffer.from(await download.arrayBuffer());
  row.downloadStatus=download.status;row.mime=download.headers.get('content-type');row.exactBytes=returned.equals(bytes);row.noStore=download.headers.get('cache-control')?.includes('no-store')===true;
  const partial=await api(false,route,'GET',undefined,{range:'bytes=0-31'});row.rangeStatus=partial.status;row.rangeExact=Buffer.from(await partial.arrayBuffer()).equals(bytes.subarray(0,32));
  const absent=await fetch('http://127.0.0.1:8080'+route);row.unauthDenied=[401,403].includes(absent.status);await absent.body?.cancel();
  row.deleteStatus=(await api(false,route,'DELETE')).status;
 }
 await api(false,'/api/auth/logout','POST','{}',{'content-type':'application/json'});
 report.complete=completeAudioReport(report);
}catch(e){report.error={type:e.name};report.complete=false;}
finally{if(!report.complete)process.exitCode=1;fs.writeFileSync('/results/audio-download.json',JSON.stringify(report,null,2)+'\n',{mode:0o600});console.log(JSON.stringify(report));}})();
}
