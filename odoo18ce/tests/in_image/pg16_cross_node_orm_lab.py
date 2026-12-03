import hashlib, os, pathlib, subprocess, sys, tarfile
from pathlib import PurePosixPath
backup='/backup/pg17-odoo-cold-7f2a-verified.tar'
expected='97f6e66a1c405c0ed91da7e7e30bc4f00ff527e35e173222a9036b5702dc3a46'
h=hashlib.sha256()
with open(backup,'rb') as f:
 for b in iter(lambda:f.read(1048576),b''): h.update(b)
if h.hexdigest()!=expected: raise RuntimeError('archive hash mismatch')
root=pathlib.Path('/work/extracted'); root.mkdir(mode=0o700)
size=count=0
with tarfile.open(backup, 'r:') as outer:
 member=outer.getmember('local_pg17_odoo_042.tar.gz')
 if not member.isfile(): raise RuntimeError('invalid addon member')
 with tarfile.open(fileobj=outer.extractfile(member),mode='r|gz') as inner:
  seen=set()
  for item in inner:
   path=PurePosixPath(item.name)
   if path.is_absolute() or '..' in path.parts or not (item.isdir() or item.isfile()): raise RuntimeError('unsafe member')
   if not path.parts or path.parts[0]!='data': continue
   if str(path) in seen: raise RuntimeError('duplicate path')
   seen.add(str(path)); count+=1; size+=item.size
   if count>12000 or size>384*1024*1024: raise RuntimeError('archive exceeds test limits')
   dest=root.joinpath(*path.parts)
   if item.isdir(): dest.mkdir(parents=True,exist_ok=True); dest.chmod(0o700)
   else:
    dest.parent.mkdir(parents=True,exist_ok=True)
    with inner.extractfile(item) as src, dest.open('xb') as out:
     while True:
      b=src.read(65536)
      if not b: break
      out.write(b)
    dest.chmod(0o600)
cluster=root/'data/postgres'; sock=pathlib.Path('/work/socket'); sock.mkdir(mode=0o700)
pg='/usr/lib/postgresql/16/bin/'
env={'PATH':'/usr/bin:/bin','HOME':'/work','TMPDIR':'/work','LANG':'C','LC_ALL':'C'}
def run(argv, timeout=90): return subprocess.run([str(x) for x in argv],env=env,check=True,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout).stdout.strip()
if (cluster/'PG_VERSION').read_text().strip()!='16': raise RuntimeError('not PG16')
state=run([pg+'pg_controldata',cluster])
if 'Database cluster state:               shut down' not in state: raise RuntimeError('not cold')
(cluster/'pg_hba.conf').write_text('local all all trust\n')
started=False
try:
 run([pg+'pg_ctl','-D',cluster,'-l','/work/pg.log','-w','-t','60','-o',"-c listen_addresses='' -c unix_socket_directories=/work/socket -c port=55432 -c shared_buffers=16MB",'start']); started=True
 def sql(q): return run([pg+'psql','-XAt','-w','-v','ON_ERROR_STOP=1','-h',sock,'-p','55432','-U','postgres','-d','pg17_synthetic','-c',q])
 if sql("SELECT name FROM res_partner WHERE ref='pg17-lab-7f2a'")!='PG17 Synthetic Partner 7f2a': raise RuntimeError('partner mismatch')
 name=sql("SELECT store_fname FROM ir_attachment WHERE name='pg17-synthetic-attachment.txt'")
 if name!='92/92bf8eb2b9987c075a50ef1463fc08be8f8798f2': raise RuntimeError('attachment mapping mismatch')
 if (root/'data/odoo/filestore/pg17_synthetic'/name).read_bytes()!=b'PG17 synthetic attachment 7f2a\n': raise RuntimeError('attachment bytes mismatch')
 fixture = """p=env['res.partner'].search([('ref','=','pg17-lab-7f2a')]); assert len(p)==1 and p.name=='PG17 Synthetic Partner 7f2a'
a=env['ir.attachment'].search([('res_model','=','res.partner'),('res_id','=',p.id),('name','=','pg17-synthetic-attachment.txt')]); assert len(a)==1 and a.raw==b'PG17 synthetic attachment 7f2a\\n'
print('CROSS_NODE_ODOO_ORM_ATTACHMENT_PASS',flush=True)"""
 cmd=['/usr/bin/odoo','shell','--config=/dev/null','--db_host=/work/socket','--db_port=55432','--db_user=odoo','--data-dir=/work/extracted/data/odoo','--addons-path=/usr/lib/python3/dist-packages/odoo/addons,/opt/woow-addons/addons','-d','pg17_synthetic','--no-http','--workers=0','--max-cron-threads=0','--log-level=error']
 result=subprocess.run(cmd,input=fixture,text=True,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=180)
 if result.returncode or 'CROSS_NODE_ODOO_ORM_ATTACHMENT_PASS' not in result.stdout: raise RuntimeError('Odoo ORM validation failed: '+result.stderr[-1200:])
 print(result.stdout.strip(),flush=True)
 print('CROSS_NODE_PG16_BACKUP_RESTORE_PARTNER_ATTACHMENT_PASS',flush=True)
finally:
 if started: run([pg+'pg_ctl','-D',cluster,'-m','fast','-w','-t','60','stop'])
