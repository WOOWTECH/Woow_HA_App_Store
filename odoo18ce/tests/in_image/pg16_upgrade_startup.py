#!/usr/bin/env python3
"""Run the actual startup migration in a disposable, network-free container.

Only synthetic data is created. Run as root with both PG16 and PG17 binaries.
The caller owns the container; this test never accepts a source data path.
"""
import hashlib
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys
import tempfile


def run(command, *, capture=False, timeout=180, payload=None):
    result = subprocess.run(command, input=payload, text=True, stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                            stderr=subprocess.PIPE, timeout=timeout, check=False,
                            env={'PATH':'/usr/bin:/bin', 'LANG':'C', 'LC_ALL':'C',
                                 'HOME':'/tmp','PGPASSFILE':'/dev/null'})
    if result.returncode:
        # Only synthetic fixtures are used, but keep a consistent redacted report.
        raise RuntimeError(f'{Path(command[0]).name} returned {result.returncode}: {result.stderr[-3000:]}')
    return result.stdout.strip() if capture else None


def pg(command, **kwargs):
    return run(['s6-setuidgid','postgres',*command],**kwargs)


def digest(root):
    h = hashlib.sha256()
    for item in sorted(root.rglob('*')):
        if item.is_symlink(): raise RuntimeError('unexpected fixture symlink')
        relative=item.relative_to(root).as_posix()
        h.update(relative.encode()+b'\0')
        if item.is_file():
            with item.open('rb') as f:
                for block in iter(lambda:f.read(1048576),b''): h.update(block)
    return h.hexdigest()


def main():
    if os.geteuid()!=0 or len(sys.argv)!=3:
        raise RuntimeError('root, migration script and fingerprint script required inside isolated test container')
    if {line.split(':')[0].strip() for line in Path('/proc/net/dev').read_text().splitlines()[2:]} != {'lo'}:
        raise RuntimeError('test requires --network none')
    migrator=Path(sys.argv[1]).resolve(strict=True)
    fingerprint=Path(sys.argv[2]).resolve(strict=True)
    root=Path(tempfile.mkdtemp(prefix='pg17-start-',dir='/work'))
    os.chmod(root,0o755)
    data=root/'data';data.mkdir(mode=0o755)
    source=data/'postgres';source.mkdir(mode=0o700)
    uid=pwd.getpwnam('postgres').pw_uid;gid=pwd.getpwnam('postgres').pw_gid
    os.chown(source,uid,gid)
    sock=root/'sock';sock.mkdir(mode=0o700);os.chown(sock,uid,gid)
    attachment=b'actual startup migrator attachment fixture\n'
    checksum=hashlib.sha1(attachment).hexdigest()
    marker=data/'odoo'/'filestore'/'fixture_odoo'/checksum[:2]
    marker.mkdir(parents=True)
    (marker/checksum).write_bytes(attachment)
    attachment_before=digest(data/'odoo')
    pg(['/usr/lib/postgresql/16/bin/initdb','-D',str(source),'--encoding=UTF8','--locale=C','--auth-local=peer','--auth-host=reject'])
    def start(major,cluster):
        pg([f'/usr/lib/postgresql/{major}/bin/pg_ctl','-D',str(cluster),'-l',str(sock/f'pg{major}.log'),
            '-o',f"-c listen_addresses='' -c unix_socket_directories='{sock}' -c port=25432",'-w','start'])
    def stop(major,cluster):
        pg([f'/usr/lib/postgresql/{major}/bin/pg_ctl','-D',str(cluster),'-m','fast','-w','stop'])
    def sql(major,db,query):
        return pg([f'/usr/lib/postgresql/{major}/bin/psql','-X','-A','-t','-w','-v','ON_ERROR_STOP=1',
                   '-h',str(sock),'-p','25432','-d',db,'-c',query],capture=True)
    def capture(label):
        config={'socket_dir':str(sock),'port':25432,'db_user':'postgres',
                'databases':['fixture_odoo'],'filestore_root':str(data/'odoo'/'filestore'),
                'writers_stopped':True}
        output=sock/(label+'.json')
        pg(['python3',str(fingerprint),'capture','--output',str(output)],
           payload=json.dumps(config))
        return output
    start(16,source)
    try:
        sql(16,'postgres','CREATE ROLE fixture_odoo LOGIN')
        sql(16,'postgres','CREATE DATABASE fixture_odoo OWNER fixture_odoo')
        sql(16,'fixture_odoo',"SET ROLE fixture_odoo; CREATE EXTENSION pg_trgm; RESET ROLE; CREATE TABLE fixture(id bigserial PRIMARY KEY, body text, payload jsonb, amount numeric(12,3)); INSERT INTO fixture(body,payload,amount) VALUES ('woowtech', '{\"key\":[1,2,3]}', 123.456); SELECT setval('fixture_id_seq',37,true)")
        sql(16,'fixture_odoo',"CREATE INDEX fixture_trgm ON fixture USING gin (body gin_trgm_ops); COMMENT ON INDEX fixture_trgm IS 'owner preservation fixture'")
        sql(16,'fixture_odoo',"ALTER TABLE fixture ADD phase character varying NOT NULL DEFAULT 'active'; ALTER TABLE fixture ADD CONSTRAINT fixture_phase_allowed CHECK (phase::text = ANY ((ARRAY['active'::character varying, 'paused'::character varying])::text[])); CREATE INDEX fixture_active ON fixture(id) WHERE phase::text = ANY ((ARRAY['active'::character varying])::text[]); CREATE VIEW fixture_phase_view AS SELECT id FROM fixture WHERE phase::text = ANY ((ARRAY['active'::character varying])::text[])")
        sql(16,'fixture_odoo',"CREATE TABLE fixture_child(extra text) INHERITS (fixture); INSERT INTO fixture_child(body,extra) VALUES ('child','inherited'); CREATE FUNCTION fixture_trigger() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END $$; CREATE TRIGGER fixture_trigger BEFORE UPDATE ON fixture FOR EACH ROW EXECUTE FUNCTION fixture_trigger(); CREATE TABLE ir_module_module(name text,state text,latest_version text); INSERT INTO ir_module_module VALUES ('base','installed',NULL); CREATE TABLE ir_config_parameter(key text,value text); INSERT INTO ir_config_parameter VALUES ('database.uuid','synthetic-identity'); CREATE TABLE ir_attachment(id integer,store_fname text,checksum text,file_size integer)")
        sql(16,'fixture_odoo',f"INSERT INTO ir_attachment VALUES (1,'{checksum[:2]}/{checksum}','{checksum}',{len(attachment)})")
        expected=sql(16,'fixture_odoo',"SELECT row_to_json(t) FROM fixture t; SELECT last_value,is_called FROM fixture_id_seq; SELECT extversion,similarity('woowtech','woowtech') FROM pg_extension WHERE extname='pg_trgm'")
        before_report=capture('before')
    finally:
        stop(16,source)
    original=digest(source)
    # Match native Supervisor restore ownership, while preserving numeric
    # ownership of the untouched source as part of rollback validation.
    for item in [source,*source.rglob('*')]: os.chown(item,0,0)
    result=run(['python3',str(migrator),'--data-root',str(data)],capture=True,timeout=600)
    preserved=data/'postgres16-preserved'
    assert preserved.is_dir(), 'original PG16 not retained'
    assert digest(preserved)==original, 'original cluster content changed'
    assert preserved.stat().st_uid==0, 'restored source ownership changed'
    assert (source/'PG_VERSION').read_text().strip()=='17'
    assert digest(data/'odoo')==attachment_before, 'filestore changed'
    start(17,source)
    try:
        actual=sql(17,'fixture_odoo',"SELECT row_to_json(t) FROM fixture t; SELECT last_value,is_called FROM fixture_id_seq; SELECT extversion,similarity('woowtech','woowtech') FROM pg_extension WHERE extname='pg_trgm'")
        assert actual==expected, 'rows, sequence or pg_trgm differ'
        version=sql(17,'postgres','SHOW server_version')
        after_report=capture('after')
        comparison=sock/'comparison.json'
        pg(['python3',str(fingerprint),'compare','--baseline',str(before_report),
            '--target',str(after_report),'--output',str(comparison)])
        comparison_data=json.loads(comparison.read_text())
    finally:
        stop(17,source)
    assert digest(preserved)==original, 'starting PG17 mutated preserved PG16'
    print(json.dumps({'passed':True,'postgres':version,'original_sha256':original,
                      'original_preserved':True,'restored_root_ownership_handled':True,
                      'rows_sequences_pg_trgm_filestore_equal':True,'fixture_directory':str(root),
                      'fingerprint_comparison':comparison_data,
                      'migration_stdout':result}))


if __name__=='__main__':
    main()
