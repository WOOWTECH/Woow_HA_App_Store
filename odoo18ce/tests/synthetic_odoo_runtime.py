"""Shared fixed synthetic Odoo child programs; no runtime imports here."""

# Install kernel socket restrictions before Odoo imports, then execute only our
# fixed source checkout. The test's parent creates every path and database.
BOOTSTRAP = r'''
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location('probe_filter', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
m.restrict_sockets()
os.execv(sys.argv[2], sys.argv[2:])
'''

ORM_CHILD = r'''
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location('probe_filter', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
m.restrict_sockets()
root, sock, data, db, user, mode, fixture_path, port = sys.argv[2:]
fixture_spec = importlib.util.spec_from_file_location('synthetic_fixture', fixture_path)
fixture = importlib.util.module_from_spec(fixture_spec); fixture_spec.loader.exec_module(fixture)
sys.path.insert(0, root)
try:
    import odoo
    from odoo.modules.registry import Registry
    odoo.tools.config.parse_config([
        '--config=/dev/null', '--no-http', '--max-cron-threads=0', '--workers=0',
        '--load=base', '--without-demo=all', '--db_host=' + sock, '--db_port=' + port,
        '--db_user=' + user, '--data-dir=' + data,
        '--addons-path=' + root + '/odoo/addons,' + root + '/addons', '--log-level=critical'])
    registry = Registry(db)
    with registry.cursor() as cr:
        env = odoo.api.Environment(cr, odoo.SUPERUSER_ID, {})
        if mode == 'seed':
            partner = env['res.partner'].create({'name': 'synthetic application fixture 824701'})
            env['ir.attachment'].create({'name': fixture.NAME, 'type': 'binary', 'raw': fixture.CONTENT,
                                         'res_model': 'res.partner', 'res_id': partner.id})
            cr.commit()
        else:
            cr.execute('SET TRANSACTION READ ONLY')
            cr.execute("SELECT current_user, current_setting('transaction_read_only')")
            assert cr.fetchone() == ('synthetic_reader', 'on')
            found = env['res.partner'].search([('name', '=', 'synthetic application fixture 824701')])
            assert len(found) == 1 and found.read(['name'])[0]['name'] == 'synthetic application fixture 824701'
            attach = env['ir.attachment'].search([('name', '=', fixture.NAME)])
            assert len(attach) == 1
            record = {key: getattr(attach, key) for key in ('name', 'res_model', 'res_id', 'file_size',
                                                            'checksum', 'store_fname', 'raw')}
            # Fixed synthetic path; never follow a path supplied by a DB record.
            import pathlib
            path = pathlib.Path(data) / 'filestore' / 'synthetic_app' / fixture.STORE_FNAME
            with path.open('rb') as f:
                disk = f.read(len(fixture.CONTENT) + 1)
            assert fixture.attachment_matches(record, found.id, disk)
            cr.rollback()
    print('ok')
except BaseException:
    print('error')
    sys.exit(1)
'''
