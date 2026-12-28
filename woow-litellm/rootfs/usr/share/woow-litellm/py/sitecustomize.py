"""WOOW PaaS litellm chart: run at start-up by every python process of the proxy
container (PYTHONPATH=/woow/py). Only installs lazy import hooks (request body cap on
the proxy app; ChatGPT sign-in guard on LiteLLM's Authenticator; the /woow/chatgpt page
on the proxy app; health checks without per-deployment prices); nothing of LiteLLM is
imported here, and a failure never stops the proxy from starting."""
import os
import sys

# LiteLLM's dashboard uses a JWT cookie as a browser-readable API key.  Keep
# the real cookie HttpOnly, while the chart's middleware gives the frontend a
# nonsecret sentinel and restores the session key only inside the proxy.  Its
# import hook is registered before the body-cap hook below: import hooks run in
# reverse registration order, so BodyLimitMiddleware is added last and remains
# the proxy's outermost middleware.
if os.environ.get("WOOW_UI_TOKEN_HTTPONLY", "true").lower() not in ("0", "false", "no", "off"):
    try:
        import woow_ui_cookie_hardening

        woow_ui_cookie_hardening.install_import_hook()
    except Exception as exc:  # noqa: BLE001 — start the proxy regardless
        print(f"woow sitecustomize: UI cookie hardening NOT installed: {exc!r}", file=sys.stderr)

# Request body cap (values litellm.maxRequestSizeMb → WOOW_MAX_REQUEST_SIZE_MB), independent of
# the ChatGPT plugin.  Registered after UI hardening so it is installed last
# on the proxy app and rejects oversized input before every downstream layer.
if os.environ.get("WOOW_MAX_REQUEST_SIZE_MB") is not None:
    try:
        import woow_body_limit

        woow_body_limit.install_import_hook()
    except Exception as exc:  # noqa: BLE001 — start the proxy regardless
        print(f"woow sitecustomize: request body cap NOT installed: {exc!r}", file=sys.stderr)

if os.environ.get("WOOW_CHATGPT_ENABLED") == "true":
    try:
        import woow_chatgpt

        woow_chatgpt.install_import_hook()
    except Exception as exc:  # noqa: BLE001 — start the proxy regardless
        print(f"woow sitecustomize: ChatGPT sign-in guard NOT installed: {exc!r}", file=sys.stderr)

# Health checks (/health, background checks, /health/test_connection) run without the
# deployment's own prices, so one priced deployment can no longer rewrite LiteLLM's shared
# price of its backend model for every unpriced sibling (files/woow_health_pricing.py).
# Independent of ChatGPT; on unless WOOW_HEALTH_PRICE_GUARD is 0/false/no/off.
if os.environ.get("WOOW_HEALTH_PRICE_GUARD", "true").lower() not in ("0", "false", "no", "off"):
    try:
        import woow_health_pricing

        woow_health_pricing.install_import_hook()
    except Exception as exc:  # noqa: BLE001 — start the proxy regardless
        print(f"woow sitecustomize: health-check price guard NOT installed: {exc!r}", file=sys.stderr)

# Budget reservation counts a request whose dict tool_choice (Anthropic {"type": "auto"|"any"|"tool"},
# OpenAI allowed_tools / custom) LiteLLM 1.104's token_counter rejects, instead of reserving the
# model's whole max_input_tokens (files/woow_budget_count.py). On unless WOOW_BUDGET_TOOL_CHOICE_COUNT
# is 0/false/no/off.
if os.environ.get("WOOW_BUDGET_TOOL_CHOICE_COUNT", "true").lower() not in ("0", "false", "no", "off"):
    try:
        import woow_budget_count

        woow_budget_count.install_import_hook()
    except Exception as exc:  # noqa: BLE001 — start the proxy regardless
        print(f"woow sitecustomize: budget tool_choice count NOT installed: {exc!r}", file=sys.stderr)
