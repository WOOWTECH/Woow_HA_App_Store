'use strict';
const assert = require('node:assert/strict');
const test = require('node:test');
const { SUPERVISOR_VARIABLES, withoutSupervisorAccess } = require('./child-env.cjs');

test('removes every Supervisor credential and keeps everything else', () => {
  const input = { PATH: '/usr/bin', HOME: '/data', OMB_PORT: '8799', SUPERVISOR_TOKEN: 'a', HASSIO_TOKEN: 'b', SUPERVISOR_SOCKET: '/run/supervisor.sock' };
  assert.deepEqual(withoutSupervisorAccess(input), { PATH: '/usr/bin', HOME: '/data', OMB_PORT: '8799' });
});

test('does not change the environment it was given', () => {
  const input = { SUPERVISOR_TOKEN: 'a', HOME: '/data' };
  withoutSupervisorAccess(input);
  assert.deepEqual(input, { SUPERVISOR_TOKEN: 'a', HOME: '/data' });
});

test('an environment without them passes through unchanged', () => {
  const input = { PATH: '/usr/bin' };
  assert.deepEqual(withoutSupervisorAccess(input), input);
});

test('lists the variables the Supervisor injects into an add-on', () => {
  for (const name of ['SUPERVISOR_TOKEN', 'HASSIO_TOKEN']) assert.ok(SUPERVISOR_VARIABLES.includes(name));
});
