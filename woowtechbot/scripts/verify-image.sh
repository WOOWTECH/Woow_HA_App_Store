#!/usr/bin/env bash
# Run on the external Docker builder with a newly built candidate only.
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
image="${1:?supply the exact local candidate image}"
# OMB_ARCH=aarch64 verifies the aarch64 image (OMB_VARIANT=lite: the Lite image, which has no tool-layer suites
# and no document-generation smokes).
# OMB_VERIFY_MEMORY lowers the runtime container limit for small hosts (a 4 GB Raspberry Pi).
arch="${OMB_ARCH:-amd64}"
variant="${OMB_VARIANT:-full}"
tools=1
if [ "$variant" = lite ]; then tools=0; fi
memory="${OMB_VERIFY_MEMORY:-4g}"
inspect_file=$(mktemp)
trap 'rm -f "$inspect_file"' EXIT
docker image inspect "$image" > "$inspect_file"
python3 "$root/scripts/check-release-inputs.py" --arch "$arch" --image-inspect "$inspect_file"
rm -f "$inspect_file"
docker image inspect --format 'Image={{.Id}} bytes={{.Size}}' "$image"
if [ "$tools" = 1 ]; then
  for suite in smoke.sh portability.sh sandbox-verify-tools.sh; do
    docker run --rm --network none --cpus 2 --memory 4g --user 1001 \
      --tmpfs /data:uid=1001,gid=1001,mode=700,size=256m \
      --mount "type=bind,src=$root/toolchain/tests,dst=/test,readonly" \
      --entrypoint bash "$image" "/test/$suite"
  done
fi
runtime=$(mktemp -d "${TMPDIR:-/tmp}/woowtechbot-runtime.XXXXXX")
name="woowtechbot-verify-${runtime##*.}"
cleanup() { docker rm -f "$name" "$name-plain" >/dev/null 2>&1 || :; rm -rf "$runtime"; }
trap cleanup EXIT
# The two allow-listed Odoo MCP hosts are read from the module inside the image under test, so no host name is repeated here.
docker run --rm --network none --entrypoint node "$image" -e '
const { DEFINITIONS: [first, second] } = require("/opt/omb-addon/odoo-mcp-settings.cjs");
console.log(JSON.stringify({ public_url: "", ingress_origin: "https://ha.example.invalid", llm_gw_enabled: false,
  [first.option]: `https://${first.host}/private_fixture_a/mcp`, [second.option]: `https://${second.host}/private_fixture_b/mcp` }));
' > "$runtime/options.json"
# A fresh installation's settings: every option is optional (0.1.9), so options.json is {} -- no HA address, no phone
# address, no Odoo MCP address (so nothing stops the Chief bot's turns early, see below).
printf '%s\n' '{}' > "$runtime/options-plain.json"
# The data directory is ephemeral and contains no user's state or logins.
docker run -d --name "$name" --network none --cpus 2 --memory "$memory" \
  --tmpfs /data:uid=1001,gid=1001,mode=700,size=256m \
  --mount "type=bind,src=$runtime/options.json,dst=/data/options.json,readonly" \
  -e OMB_CONTROL_PLANE_URL= -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 \
  -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 \
  -e SUPERVISOR_TOKEN=verify-placeholder -e HASSIO_TOKEN=verify-placeholder -e SUPERVISOR_SOCKET=/run/verify-placeholder.sock \
  "$image" >/dev/null
# The engines the image carries are the ones source.lock.json names.
expected_engines=$(python3 - "$root/source.lock.json" <<'PY'
import json, sys
names = {'@anthropic-ai/claude-code': 'claude', '@openai/codex': 'codex'}
specs = [spec.rsplit('@', 1) for spec in json.load(open(sys.argv[1]))['engines'].split()]
print(json.dumps({names[name]: version for name, version in specs}))
PY
)
expected_edition=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["version"])' "$root/source.lock.json")
docker exec -i -e "EXPECTED_ENGINES=$expected_engines" -e "EXPECTED_EDITION=$expected_edition" "$name" node --input-type=module <<'NODE'
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { setTimeout } from 'node:timers/promises';
const base='http://127.0.0.1:8799';
let healthy=false;
for(let n=0;n<120;n++) {
  try { healthy=(await fetch(base+'/api/health')).ok; } catch {}
  if(healthy) break;
  await setTimeout(250);
}
assert(healthy,'server did not become healthy');
const pairing=await (await fetch(base+'/api/auth/pairing',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({scopes:['client']})})).json();
const pairedResponse=await fetch(base+'/api/auth/pair',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({code:pairing.code,cookie:true})});
assert.equal(pairedResponse.status,200,'synthetic client pairing failed');
const paired=await pairedResponse.json();
const cookie=pairedResponse.headers.get('set-cookie')?.split(';')[0];
assert(cookie && paired.session?.id,'synthetic client session is missing');
const sessionHeaders={cookie,'x-woowtech-session-id':paired.session.id};
const session=await (await fetch(base+'/api/auth/session',{headers:sessionHeaders})).json();
assert.equal(session.kind,'session','synthetic client is not authenticated');
assert.equal(session.id,paired.session.id,'session ID changed after pairing');
assert.equal(session.capabilities?.woowtechAndroidPush,1,'Android Direct push patch is missing from client sessions');
assert.equal(session.woowtechAndroidPush?.enabled,false,'Android push must be disabled by default');
const logout=await fetch(base+'/api/auth/logout',{method:'POST',headers:{...sessionHeaders,'content-type':'application/json'},body:'{}'});
assert.equal(logout.status,200,'synthetic client logout failed');
const afterLogout=await (await fetch(base+'/api/auth/session',{headers:sessionHeaders})).json();
assert.notEqual(afterLogout.kind,'session','synthetic client session survived logout');
for (const port of [8093,8094]) {
  const gateway=await fetch(`http://127.0.0.1:${port}/healthz`);
  assert.equal(gateway.status,200,`isolated MCP gateway ${port} did not start`);
}
const expected=new Map([
  ['ha_apporo_odoo_ro','http://127.0.0.1:8093/mcp'],
  ['ha_woow_prod_odoo_ro','http://127.0.0.1:8094/mcp'],
]);
let managed;
for(let n=0;n<120;n++) {
  managed=await (await fetch(base+'/api/mcp/servers')).json();
  const ready=managed.servers.filter(server=>expected.has(server.name));
  if(ready.length===expected.size && ready.every(server=>server.enabled===true)) break;
  await setTimeout(250);
}
for (const server of managed.servers.filter(server=>expected.has(server.name))) {
  assert.equal(server.url,expected.get(server.name));
  assert.equal(server.enabled,true);
  expected.delete(server.name);
}
assert.equal(expected.size,0,'managed MCP entries were not installed');
const edition=await (await fetch(base+'/api/edition')).json();
assert.equal(edition.edition,'oss');
// What's new, Send feedback and About's release notes open this add-on's repository (OMB_PRODUCT_REPOSITORY in the image).
const brand=await (await fetch(base+'/api/brand')).json();
assert.equal(brand.repository,'https://github.com/WOOWTECH/Woow_ha_woowtechbot_add_on','the server does not name the add-on repository');
// About's first line names this add-on's version (OMB_EDITION_VERSION, the image's BUILD_VERSION) with the core's.
assert.equal(brand.editionVersion,process.env.EXPECTED_EDITION,'the server does not report the add-on version');
// The Claude engine's SDK is part of /app/duckdb. Grok Build's is Cursor's and proprietary: it is not in the image,
// and the engine then says it is unavailable instead of failing.
const claudeSdk='/app/duckdb/node_modules/@anthropic-ai/claude-agent-sdk/sdk.mjs';
assert(existsSync(claudeSdk),'the Claude engine SDK is not in /app/duckdb');
assert.equal(typeof (await import(claudeSdk)).query,'function','the Claude engine SDK does not load');
assert(!existsSync('/app/duckdb/node_modules/@cursor'),'a proprietary Grok Build SDK is in the image');
const { instances }=await (await fetch(base+'/api/instances')).json();
const grokBuild=instances.find(instance=>instance.driverKind==='grokBuild');
assert(!grokBuild||grokBuild.snapshot.state==='unavailable','Grok Build reports itself available without its SDK');
// addon/data-format-notice.cjs speaks for the format the first start leaves behind.
assert.equal(JSON.parse(readFileSync('/data/.openmausbot/data-format.json','utf8')).format,2,'the server leaves another data format: update addon/data-format-notice.cjs');
const unpaired=await fetch('http://127.0.0.1:8080/api/config');
assert([401,403].includes(unpaired.status),'public edge admitted an unpaired request');
const forged=await fetch('http://127.0.0.1:8099/api/config',{headers:{
  'x-ingress-path':'/api/hassio_ingress/fake','origin':'https://ha.example.invalid'
}});
assert.equal(forged.status,403,'ingress edge admitted a non-Supervisor source');
const { execFileSync }=await import('node:child_process');
const versions={};
const expectedEngines=JSON.parse(process.env.EXPECTED_ENGINES);
for(const command of ['claude','codex']) {
  versions[command]=execFileSync(command,['--version'],{encoding:'utf8',timeout:15000}).trim();
  assert(versions[command].includes(expectedEngines[command]),`${command} is not the locked version ${expectedEngines[command]}`);
}
console.log(JSON.stringify({healthy,edition:edition.edition,repository:brand.repository,editionVersion:brand.editionVersion,unpaired:unpaired.status,forgedIngress:forged.status,engines:versions,grokBuild:grokBuild?.snapshot.state??'not listed'}));
NODE
# Supervisor credentials are for the add-on's own (root) processes: nothing running as the app user (the upstream server and every
# command the AI runs) may inherit them. Run as that user: it can read only its own processes' environment, which is the point.
docker exec -i --user 1001:1001 "$name" node --input-type=module <<'NODE'
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
let checked=0, withImageSettings=0;
for (const pid of readdirSync('/proc').filter(entry=>/^\d+$/.test(entry))) {
  if (Number(pid)===process.pid) continue;   // this checker was started by `docker exec` and carries the container's own environment
  let environment;
  try { environment=readFileSync(`/proc/${pid}/environ`,'latin1'); } catch { continue; }
  checked++;
  for (const name of ['SUPERVISOR_TOKEN','HASSIO_TOKEN','SUPERVISOR_SOCKET']) assert(!new RegExp('(^|\\0)'+name+'=').test(environment),`${name} reached app-user process ${pid}`);
  // The launcher hands the image's settings on to the server (and so to everything it starts).
  if (['OMB_BOT_BOX=0','OMB_THREAD_ROWS=off','OMB_IMAGE_ENGINES=1'].every(setting=>environment.split('\0').includes(setting))) withImageSettings++;
}
assert(checked>0,'no app-user process was readable, so nothing was checked');
assert(withImageSettings>0,'the server does not run with the image settings OMB_BOT_BOX=0, OMB_THREAD_ROWS=off and OMB_IMAGE_ENGINES=1');
console.log(JSON.stringify({appUserProcessesWithoutSupervisorCredentials:checked,appUserProcessesWithImageSettings:withImageSettings}));
NODE
if [ "$tools" = 1 ]; then
  timeout 90 docker exec -i --user 1001:1001 "$name" /bin/bash -lc 'python3 -' < "$root/scripts/file-generation-smoke.py"
  timeout 10 docker exec -i --user 1001:1001 "$name" /bin/bash -c 'umask 077; cat > /tmp/generate.py' < "$root/scripts/file-generation-smoke.py"
  timeout 250 docker exec -i --user 1001:1001 -e HOME=/data -e OMB_DATA_DIR=/data/.openmausbot "$name" node --input-type=module < "$root/scripts/file-delivery-smoke.mjs"
  timeout 510 docker exec -i --user 1001:1001 -e HOME=/data -e OMB_DATA_DIR=/data/.openmausbot -e FILE_DELIVERY_CREATE=1 -e FILE_DELIVERY_RICH=1 "$name" node --input-type=module < "$root/scripts/file-delivery-smoke.mjs"
  # document_read on a PDF, an XLSX and a CSV: real upload, tool call and parser, scripted loopback model (the same file as PaaS's smoke).
  timeout 240 docker exec -i --user 1001:1001 -e HOME=/data -e OMB_DATA_DIR=/data/.openmausbot "$name" node --input-type=module < "$root/scripts/test-candidate-document-read.mjs"
fi
docker inspect --format 'Runtime state={{.State.Status}} oom={{.State.OOMKilled}}' "$name"
# A fresh installation with options.json {} (every image variant). With the fixture addresses above, the unreachable Odoo
# MCP servers end the Chief bot's turn before its model is asked; here the Chief does reach the model with the server's
# incident report about the expected missing-file refusal, so the attach-file smoke below must tell that report apart
# from the turn it checks.
docker rm -f "$name" >/dev/null
docker run -d --name "$name-plain" --network none --cpus 2 --memory "$memory" \
  --tmpfs /data:uid=1001,gid=1001,mode=700,size=256m \
  --mount "type=bind,src=$runtime/options-plain.json,dst=/data/options.json,readonly" \
  -e OMB_CONTROL_PLANE_URL= -e OMB_DISABLE_MODEL_MANIFEST_FETCH=1 \
  -e OMB_DISABLE_MODEL_CATALOG_FETCH=1 \
  -e SUPERVISOR_TOKEN=verify-placeholder -e HASSIO_TOKEN=verify-placeholder -e SUPERVISOR_SOCKET=/run/verify-placeholder.sock \
  "$image" >/dev/null
docker exec -i "$name-plain" node --input-type=module <<'NODE'
import assert from 'node:assert/strict';
import { setTimeout } from 'node:timers/promises';
let healthy=false;
for(let n=0;n<120&&!healthy;n++) { try { healthy=(await fetch('http://127.0.0.1:8799/api/health')).ok; } catch {} if(!healthy) await setTimeout(250); }
assert(healthy,'server with options.json {} did not become healthy');
const { servers }=await (await fetch('http://127.0.0.1:8799/api/mcp/servers')).json();
assert(!servers.some(server=>/odoo/i.test(server.name)),'an Odoo MCP server is installed without its setting');
// The add-on's own edge (phone/browser port) answers too, so the launcher started with no options at all.
const edge=await fetch('http://127.0.0.1:8080/api/health');
assert.equal(edge.status,200,'the add-on edge did not start with options.json {}');
console.log(JSON.stringify({emptyOptionsHealthy:true,odooMcpServers:0}));
NODE
docker logs "$name-plain" 2>&1 | grep -F 'settings: ingress_origin is empty' >/dev/null
if docker logs "$name-plain" 2>&1 | grep -E '^startup:|is off:' >/dev/null; then echo 'options.json {} logged a startup error or a notice' >&2; exit 1; fi
if [ "$tools" = 1 ]; then
  timeout 10 docker exec -i --user 1001:1001 "$name-plain" /bin/bash -c 'umask 077; cat > /tmp/generate.py' < "$root/scripts/file-generation-smoke.py"
  timeout 250 docker exec -i --user 1001:1001 -e HOME=/data -e OMB_DATA_DIR=/data/.openmausbot "$name-plain" node --input-type=module < "$root/scripts/file-delivery-smoke.mjs"
  docker inspect --format 'Runtime state (no Odoo MCP)={{.State.Status}} oom={{.State.OOMKilled}}' "$name-plain"
fi
