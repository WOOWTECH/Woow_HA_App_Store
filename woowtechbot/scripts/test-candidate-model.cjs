const http=require('node:http'), fs=require('node:fs'), {execFileSync}=require('node:child_process'), {createHash}=require('node:crypto');
const socket=fs.readdirSync('/tmp').filter(x=>x.startsWith('omb-edge-')).map(x=>`/tmp/${x}/http.sock`).find(fs.existsSync);
if(!socket) throw Error('isolated app socket not found');
const env={...process.env, OMB_TUNNEL_SOCKET:socket,HOME:'/data', OPENMAUSBOT_URL:'http://127.0.0.1:8080'};
let fixtureToken='';
const png=fs.readFileSync('/fixture/red.png');
function api(method,path,body,contentType='application/json'){return new Promise((resolve,reject)=>{const req=http.request({socketPath:socket,path,method,headers:{'content-type':contentType,...(fixtureToken?{authorization:`Bearer ${fixtureToken}`}:{})}},res=>{let data='';res.on('data',b=>data+=b);res.on('end',()=>{if(res.statusCode>=300)return reject(Error(`${path} HTTP ${res.statusCode}`));try{resolve(JSON.parse(data))}catch(e){reject(e)}})});req.on('error',reject); if(body) req.write(Buffer.isBuffer(body)?body:JSON.stringify(body));req.end()})}
function cli(args){const text=execFileSync('openmausbot',[...args,'--json'],{env,encoding:'utf8',timeout:120000,stdio:['ignore','pipe','ignore']});const r=JSON.parse(text);if(r.ok===false)throw Error('CLI request failed');return r;}
(async()=>{
 let id;
 const phase=process.argv[2] || 'create';
 if(phase==='restart'){const saved=JSON.parse(fs.readFileSync('/data/.model-test.json','utf8')); fixtureToken=saved.token; env.OPENMAUSBOT_TOKEN=fixtureToken; id=saved.botId;} else {
 const pairOutput=execFileSync('node',['/app/dist-server/pair-cli.js'],{env,encoding:'utf8',stdio:['ignore','pipe','ignore']});
 const code=/\b[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}\b/.exec(pairOutput)?.[0]; if(!code) throw Error('fixture pairing code unavailable');
 const paired=await api('POST','/api/auth/pair',{code}); fixtureToken=paired.token; if(!fixtureToken) throw Error('fixture pairing failed'); env.OPENMAUSBOT_TOKEN=fixtureToken;
 const cfg=await api('PATCH','/api/config',{openaiCompat:{key:'synthetic-fixture-key',url:'http://127.0.0.1:8092/v1',model:'woowtech/claude-haiku-5-5'}}); if(!cfg.openaiCompat?.configured) throw Error('provider config failed');
 await api('POST','/api/instances/openaiCompat/refresh-models',{});
 const created=cli(['new-bot','Isolated Image E2E','--model','openaiCompat/woowtech/claude-haiku-5-5']);
 const bot=created.bot || created; id=bot.id || created.botId; if(!id) throw Error('new-bot result missing ID');
 fs.writeFileSync('/data/.model-test.json',JSON.stringify({token:fixtureToken,botId:id}),{mode:0o600});
 }
 const upload=await api('POST','/api/attachments',png,'image/png');
 const prompt=`What is the color of the image? Answer with one English word only.\n\n<attached-image path="${upload.path}" name="fixture.png" />`;
 const outcome=cli(['run',id,prompt,'--timeout','90s']);
 const reply=outcome.reply?.text; const recognizedRed=typeof reply==='string' && /^red[.!]?$/i.test(reply.trim()); fs.writeFileSync('/evidence/app-'+phase+'.json',JSON.stringify({phase,botCreated:phase==='create',existingBotAndSession:phase==='restart',upload:true,pngSha256:createHash('sha256').update(png).digest('hex'),recognizedRed},null,2)); if(!recognizedRed) throw Error('model reply did not identify red');
 console.log('isolated app conversation finished');
})().catch(e=>{console.error('isolated model test failed');process.exit(1)});
