import assert from 'node:assert/strict';
import { readFile, stat } from 'node:fs/promises';

const phase = process.argv[2];
const admins = ['existing-admin@upgrade.example.invalid'];
async function api(method, body) {
  const response = await fetch('http://127.0.0.1:8799/api/config', {
    method, headers: { 'content-type': 'application/json' },
    ...(body ? { body: JSON.stringify(body) } : {}), signal: AbortSignal.timeout(10_000),
  });
  assert(response.ok, 'config_api_failed');
  return response.json();
}
try {
  if (phase === 'old-admin') {
    await api('PATCH', { signIn: { admins, members: [] } });
    assert.deepEqual((await api('GET')).signIn.admins, admins, 'existing_admin_saved');
  } else if (phase === 'new-admin') {
    assert.deepEqual((await api('GET')).signIn.admins, admins, 'upgrade_must_preserve_existing_admin');
    const marker = await stat('/data/.openmausbot/.admin-email-seeded');
    assert.equal(marker.uid, 1001, 'seed_marker_owner');
    assert.equal(marker.mode & 0o777, 0o600, 'seed_marker_mode');
    const unauth = await fetch('http://127.0.0.1:8080/api/bots', { signal: AbortSignal.timeout(5_000) });
    assert.equal(unauth.status, 403, 'unpaired_client_stays_denied');
    const state = JSON.parse(await readFile('/fixture/state.json', 'utf8'));
    await api('PATCH', { profile: { aboutMe: state.profileAboutMe + ' changed on upgraded version' } });
    assert.equal((await api('GET')).profile.aboutMe, state.profileAboutMe + ' changed on upgraded version', 'new_version_write');
  } else if (phase === 'restored-old') {
    assert.deepEqual((await api('GET')).signIn.admins, admins, 'restored_admin');
    await assert.rejects(stat('/data/.openmausbot/.admin-email-seeded'), { code: 'ENOENT' });
    const data = await stat('/data/.openmausbot');
    assert.equal(data.uid, 1001, 'restored_data_owner');
  } else throw new Error('unknown_phase');
  console.log(JSON.stringify({ ok: true, phase }));
} catch (error) {
  console.log(JSON.stringify({ ok: false, phase, error: /^[a-z_]+$/.test(error.message) ? error.message : 'upgrade_assertion_failed' }));
  process.exitCode = 1;
}
