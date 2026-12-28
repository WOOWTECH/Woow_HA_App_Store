"""Verify the reviewed host adapter is complete, pinned and untampered."""
import ast
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
root=Path(__file__).resolve().parents[1]
vendor=root/'vendor/paseo'
pin=json.loads((vendor/'PROVENANCE.json').read_text())
assert pin['repository']=='https://github.com/WOOWTECH/hermes-paseo-plugin'
# The commit is written once, in PROVENANCE.json; test-paseo-pin.py checks it against GitHub
# (the v0.1.5-rc.6 tag once it exists, else the reviewed candidate marked pre_tag_candidate).
assert re.fullmatch(r'[0-9a-f]{40}',pin['commit']),'full 40-hex commit'
assert pin['version']=='0.1.5-rc.6'
assert set(pin)-{'pre_tag_candidate'}=={'repository','commit','version','source_directory','sha256'},'no local patch'
assert set(pin['sha256'])=={'dashboard_control.py','profile_lifecycle.py','resource_limits.py','hermes'}
assert pin['sha256']=={
 'hermes':'5f21791f51db6a44233e4817cf7cfe733b7851e08dcc6c99dddcfc59918e8bf1',
 'dashboard_control.py':'10a3e345b62e8ebf046aeef337f1d24f636de8ac33886bd6cd1b21b1a65f6221',
 'profile_lifecycle.py':'3768bc96572512eb8040231641fe16d39611dd9e8b16153c79d31584c0ab1b55',
 'resource_limits.py':'2195c5b2c5a88f6ddc81c24fe606b6a1911b1d7a2be6f48cc7eb86350f37512d',
}
# 0.1.22: the host files of v0.1.5-rc.6, byte-identical to rc.5 (add-on 0.1.19-0.1.21; no local
# patch). dashboard_control.py carries the HA Ingress proof check upstream; the other three are
# byte-identical to rc.4.
for name,digest in pin['sha256'].items():
 data=(vendor/name).read_bytes()
 assert hashlib.sha256(data).hexdigest()==digest,name+' differs from reviewed source'
 if name.endswith('.py'):ast.parse(data)
control=(vendor/'dashboard_control.py').read_text()
for text in ("INGRESS_PROOF_HEADER = 'x-forwarded-woow-ingress-proof'",
             "INGRESS_PROOF_FILE = 'HERMES_PASEO_INGRESS_PROOF_FILE'",
             'hmac.compare_digest(supplied, secret)',
             "return origin(proto + '://' + host) == actual",
             'if close_direction and (ingress_proof_attests(request) or browser_attests_same_origin(request)):'):
 assert text in control,text
assert 'MIT License' in (vendor/'LICENSE').read_text()
dockerfile=(root/'Dockerfile').read_text()
assert 'COPY --chmod=0555 vendor/paseo/hermes /opt/hermes/.venv/bin/hermes' in dockerfile
assert 'vendor/paseo/dashboard_control.py vendor/paseo/profile_lifecycle.py vendor/paseo/resource_limits.py /opt/hermes-paseo-dashboard-control/' in dockerfile
assert 'HERMES_PASEO_INGRESS_ORIGIN' in (vendor/'dashboard_control.py').read_text()
with tempfile.TemporaryDirectory() as td:
 work=Path(td);source=work/'source';remote=work/'remote.git';checkout=work/'checkout'
 subprocess.run(['git','init','-q',str(source)],check=True)
 subprocess.run(['git','-C',str(source),'config','user.name','test'],check=True)
 subprocess.run(['git','-C',str(source),'config','user.email','test@example.invalid'],check=True)
 (source/'plugin.yaml').write_text('version: old\n')
 subprocess.run(['git','-C',str(source),'add','plugin.yaml'],check=True)
 subprocess.run(['git','-C',str(source),'commit','-qm','old'],check=True)
 subprocess.run(['git','init','--bare','-q',str(remote)],check=True)
 subprocess.run(['git','-C',str(source),'remote','add','origin',str(remote)],check=True)
 subprocess.run(['git','-C',str(source),'push','-q','-u','origin','HEAD:main'],check=True)
 subprocess.run(['git','clone','-q','--branch','main',str(remote),str(checkout)],check=True)
 marker=checkout/'.omnigent-installation.json';marker.write_text('{"id":"preserved"}\n')
 config=checkout/'.git/config';config_before=config.read_bytes();config_mtime=config.stat().st_mtime_ns
 checkout_inode=checkout.stat().st_ino
 (source/'plugin.yaml').write_text('version: new\n')
 subprocess.run(['git','-C',str(source),'commit','-qam','new'],check=True)
 new_sha=subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip()
 subprocess.run(['git','-C',str(source),'push','-q','origin','HEAD:main'],check=True)
 assert subprocess.check_output(['git','-C',str(checkout),'status','--porcelain','--untracked-files=no'],text=True)==''
 subprocess.run(['git','-C',str(checkout),'fetch','-q','origin',new_sha],check=True)
 subprocess.run(['git','-C',str(checkout),'merge','-q','--ff-only','FETCH_HEAD'],check=True)
 assert subprocess.check_output(['git','-C',str(checkout),'rev-parse','HEAD'],text=True).strip()==new_sha
 assert checkout.stat().st_ino==checkout_inode
 assert marker.read_text()=='{"id":"preserved"}\n'
 assert config.read_bytes()==config_before and config.stat().st_mtime_ns==config_mtime
print('Paseo host provenance and packaging: ok')
