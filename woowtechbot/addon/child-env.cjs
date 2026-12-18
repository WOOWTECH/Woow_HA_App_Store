'use strict';

// The Supervisor injects these for the add-on's own use. The upstream server and every command the AI runs inherit the
// environment this add-on hands them, and nothing the add-on starts uses a Supervisor credential, so none of them may see one.
const SUPERVISOR_VARIABLES = Object.freeze(['SUPERVISOR_TOKEN', 'HASSIO_TOKEN', 'SUPERVISOR_SOCKET']);

function withoutSupervisorAccess(environment) {
  const result = { ...environment };
  for (const name of SUPERVISOR_VARIABLES) delete result[name];
  return result;
}

module.exports = { SUPERVISOR_VARIABLES, withoutSupervisorAccess };
