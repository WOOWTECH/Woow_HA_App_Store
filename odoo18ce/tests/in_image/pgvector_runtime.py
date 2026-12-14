#!/usr/bin/env python3
"""Real PG17 vector/locale persistence check in a disposable CI container.

Run as the postgres OS user with --network none --read-only and a bounded
/tmp tmpfs. No service, source volume, Supervisor, Odoo registry or dump input
is accepted. Only this test's freshly created cluster may be stopped.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile

BIN = Path('/usr/lib/postgresql/17/bin')


def run(argv):
    result = subprocess.run(argv, text=True, capture_output=True, timeout=60,
                            env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C',
                                 'PGPASSFILE': '/dev/null', 'PGCONNECT_TIMEOUT': '5'})
    if result.returncode:
        raise RuntimeError(f'{Path(argv[0]).name} failed: {result.stderr[-2000:]}')
    return result.stdout.strip()


def main():
    if os.geteuid() == 0:
        raise RuntimeError('unprivileged postgres OS user required')
    interfaces = {line.split(':')[0].strip()
                  for line in Path('/proc/net/dev').read_text().splitlines()[2:]}
    if interfaces != {'lo'}:
        raise RuntimeError('isolated network required')
    root = Path(tempfile.mkdtemp(prefix='pgvector-runtime-', dir='/tmp'))
    cluster = root / 'postgres'
    socket = root / 'socket'
    socket.mkdir(mode=0o700)
    run([str(BIN / 'initdb'), '-D', str(cluster), '--encoding=UTF8', '--locale=C',
         '--auth-local=peer', '--auth-host=reject', '--username=postgres'])
    started = False

    def start():
        nonlocal started
        # pg_ctl can time out after starting the server: cleanup examines this
        # new cluster's pid file even when the command itself raises.
        started = True
        run([str(BIN / 'pg_ctl'), '-D', str(cluster), '-l', str(root / 'postgres.log'),
             '-o', "-c listen_addresses='' -c unix_socket_directories=" + str(socket)
             + ' -c unix_socket_permissions=0700 -c shared_buffers=16MB',
             '-w', '-t', '30', 'start'])

    def stop():
        nonlocal started
        run([str(BIN / 'pg_ctl'), '-D', str(cluster), '-m', 'fast', '-w', '-t', '30', 'stop'])
        if (cluster / 'postmaster.pid').exists():
            raise RuntimeError('test cluster did not stop')
        started = False

    def sql(database, statement):
        return run([str(BIN / 'psql'), '-X', '-q', '-A', '-t', '-w', '-v', 'ON_ERROR_STOP=1',
                    '-h', str(socket), '-p', '5432', '-U', 'postgres', '-d', database, '-c', statement])

    def observe():
        return json.loads(sql('vector_fixture', """
            SELECT json_build_object(
              'major',current_setting('server_version_num')::int/10000,
              'extension',(SELECT json_build_array(e.extversion,n.nspname,
                  pg_get_userbyid(e.extowner),a.superuser,a.trusted)
                FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace
                JOIN pg_available_extension_versions a ON a.name=e.extname AND a.version=e.extversion
                WHERE e.extname='vector'),
              'locale',(SELECT json_build_array(datcollate,datctype,datlocprovider,
                  pg_encoding_to_char(encoding)) FROM pg_database WHERE datname=current_database()),
              'rows',(SELECT count(*) FROM embeddings),
              'nearest',(SELECT id FROM embeddings ORDER BY embedding <-> '[42,1,0]' LIMIT 1),
              'valid_indexes',(SELECT count(*) FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
                  WHERE c.relname IN ('embeddings_hnsw','embeddings_ivfflat') AND i.indisvalid),
              'distance',(SELECT '[1,0,0]'::vector <-> '[0,1,0]'::vector))
        """))

    try:
        start()
        sql('postgres', 'CREATE ROLE vector_application NOSUPERUSER NOCREATEDB NOCREATEROLE')
        sql('postgres', "CREATE DATABASE vector_fixture OWNER vector_application TEMPLATE template0 "
            "ENCODING 'UTF8' LOCALE_PROVIDER libc LC_COLLATE 'en_US.utf8' LC_CTYPE 'en_US.utf8'")
        sql('vector_fixture', "CREATE EXTENSION vector WITH SCHEMA public VERSION '0.8.7'")
        sql('vector_fixture', """
            SET ROLE vector_application;
            CREATE TABLE embeddings(id integer PRIMARY KEY, embedding vector(3));
            INSERT INTO embeddings SELECT n, ARRAY[n,1,0]::vector FROM generate_series(1,128) n;
            CREATE INDEX embeddings_hnsw ON embeddings USING hnsw (embedding vector_l2_ops);
            CREATE INDEX embeddings_ivfflat ON embeddings USING ivfflat (embedding vector_l2_ops) WITH (lists=4);
        """)
        before = observe()
        assert before['major'] == 17
        assert before['extension'] == ['0.8.7', 'public', 'postgres', True, False]
        assert before['locale'] == ['en_US.utf8', 'en_US.utf8', 'c', 'UTF8']
        assert before['rows'] == 128 and before['nearest'] == 42 and before['valid_indexes'] == 2
        assert abs(before['distance'] - 2**0.5) < 1e-12
        stop()
        start()
        assert observe() == before, 'vector/locale/data changed across clean PG17 restart'
        stop()
        assert 'shut down' in run([str(BIN / 'pg_controldata'), str(cluster)])
        print('pgvector-runtime: ok')
    finally:
        if started and (cluster / 'postmaster.pid').exists():
            stop()
        # The container owns the tmpfs. Preserve failed fixture data until the
        # runner disposes of that container; never remove a potentially live DB.


if __name__ == '__main__':
    main()
