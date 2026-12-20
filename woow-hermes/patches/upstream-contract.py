#!/usr/bin/env python3
"""Exercise upstream contracts that supersede the old WOOW login/OAuth patches.

Runs against the digest-pinned image during its build. No real account, network
connection, credentials or model is used.
"""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace

parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, default=Path("/opt/hermes"))
args = parser.parse_args()
sys.path.insert(0, str(args.root))

from hermes_cli.dashboard_auth import login_page
from tools.mcp.dashboard_oauth import DashboardOAuthFlow

prefix = "/api/hassio_ingress/" + "a" * 32
original = login_page.list_session_providers
original_interactive = login_page.list_interactive_providers
try:
    login_page.list_session_providers = lambda: [
        SimpleNamespace(name="password", display_name="Password", supports_password=True),
        SimpleNamespace(name="oauth", display_name="OAuth", supports_password=False),
    ]
    login_page.list_interactive_providers = login_page.list_session_providers
    rendered = login_page.render_login_html(prefix=prefix)
    assert f'data-prefix="{prefix}"' in rendered
    assert "fetch(prefix + '/auth/password-login'" in rendered
    assert f'href="{prefix}/auth/login?provider=oauth"' in rendered
    assert "https://fonts.googleapis.com" in rendered
    assert f"{prefix}/https://" not in rendered
    assert "window.location.assign((data && data.next) || (prefix + '/'))" in rendered
    bare = login_page.render_login_html()
    assert 'href="/auth/login?provider=oauth"' in bare
finally:
    login_page.list_session_providers = original
    login_page.list_interactive_providers = original_interactive

flow = DashboardOAuthFlow(flow_id="synthetic", server_name="test",
                         hermes_home="/tmp", redirect_uri="https://example.invalid/callback")
flow.expected_state = "test-state"
try:
    flow.deliver_callback(code="test-code", state="wrong-state", error=None, iss="https://issuer.invalid")
except ValueError:
    pass
else:
    raise AssertionError("OAuth state mismatch was accepted")
flow.deliver_callback(code="test-code", state="test-state", error=None, iss="https://issuer.invalid")
assert asyncio.run(flow.wait_for_callback(timeout=1)) == ("test-code", "test-state", "https://issuer.invalid")
source = (args.root / "tools/mcp/oauth.py").read_text()
assert "_authorization_code_result(*await dashboard_flow.wait_for_callback())" in source
# Approval gate behavior is separately exercised by test-approval-gate.py inside
# both the candidate and published image; this verifies its current shared path.
source = (args.root / "approval/gate.py").read_text()
assert "def _presence(" in source and "_NOTIFIER_BLIND_APPROVAL_PLATFORMS" in source
stamp = json.loads((args.root / "install-stamp.json").read_text())
assert stamp["baseVersion"] == "0.23.6", "upstream image version differs from the reviewed release"
assert stamp["commit"] == "a6d60eda2aa6d0bf59189a79647ca8e35600a141", "upstream image commit differs from the tag"
from hermes_cli.version_info import get_version_info
info = get_version_info()
assert info.base_version == "0.23.6" and info.commit == stamp["commit"]
print("upstream v0.23.6 image provenance, HA login, OAuth state/issuer and approval contracts: ok")
