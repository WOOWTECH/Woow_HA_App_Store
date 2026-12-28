"""WOOW PaaS litellm chart: a health check must not rewrite LiteLLM's shared price table.

Why (Token Plan incident 2026-12-19, svc-a8389061): LiteLLM 1.104.0 health checks (GET /health, the
background health checks, POST /health/test_connection) call litellm.ahealth_check(<the deployment's
litellm_params>) directly, without the router. When those params carry the deployment's own prices
(input_cost_per_token, output_cost_per_token, cache_*_token_cost, ...), completion() calls
_register_custom_pricing_for_request. That function registers a price under the deployment's id only when
the router put the id in the request metadata; a health check has none, so it takes the legacy direct-SDK
path and writes the prices under the SHARED "<provider>/<model>" key, which register_model resolves to the
built-in entry of the backend model. From then on every deployment of that backend model WITHOUT its own
price is billed at the price of whichever priced deployment was health-checked last. Measured: one
08:18:44 health check of a model group holding an Opus deployment priced as Sonnet halved the recorded
cost of every unpriced Opus deployment (LiteLLM_SpendLogs) until prices were pinned; an Opus deployment
priced as Haiku would have cut it to 1/40. Routed requests are not affected: the router passes the
deployment id and the prices go under that id only.

What: when litellm.proxy.proxy_server has been imported, litellm.ahealth_check (and
litellm.main.ahealth_check, if it is the same function) is wrapped. When the params of a health check carry
a custom price, the check runs with a COPY of them without the custom-pricing fields (LiteLLM's own list,
CustomPricingLiteLLMParams); otherwise LiteLLM receives the very same dict as before. Same model,
endpoint, credentials, mode and probe; the caller's dict keeps its prices. The only other difference: the
health check's own few tokens are costed from the built-in price table instead of the deployment's price.

WOOW_HEALTH_PRICE_GUARD: on unless "0", "false", "no" or "off". Installed by sitecustomize; a failure never
stops the proxy, and a failure while stripping falls back to LiteLLM's own behavior for that call.
"""
from __future__ import annotations

import functools
import importlib.abc
import os
import sys
import threading

ENV = "WOOW_HEALTH_PRICE_GUARD"
PROXY_TARGET = "litellm.proxy.proxy_server"
MARK = "__woow_health_price_guard__"


def _log(msg: str) -> None:
    print(f"woow health-price-guard: {msg}", file=sys.stderr, flush=True)


def enabled() -> bool:
    return (os.environ.get(ENV) or "true").strip().lower() not in ("0", "false", "no", "off")


def pricing_fields() -> frozenset:
    """The per-deployment price fields completion() would register (LiteLLM's own list)."""
    from litellm.types.utils import CustomPricingLiteLLMParams

    return frozenset(CustomPricingLiteLLMParams.model_fields)


def strip_prices(params, fields):
    """A copy of `params` without price fields, or `params` itself when it carries none."""
    if isinstance(params, dict) and any(key in fields for key in params):
        return {key: value for key, value in params.items() if key not in fields}
    return params


def guard(original, fields):
    """Wrap ahealth_check(model_params, mode=..., prompt=..., input=...) once."""
    if getattr(original, MARK, False):
        return original

    @functools.wraps(original)
    async def ahealth_check(*args, **kwargs):
        try:
            if "model_params" in kwargs:
                kwargs["model_params"] = strip_prices(kwargs["model_params"], fields)
            elif args:
                args = (strip_prices(args[0], fields),) + tuple(args[1:])
        except Exception as exc:  # noqa: BLE001 -- a health check must still run
            _log(f"WARNING prices not stripped for this health check: {exc!r}")
        return await original(*args, **kwargs)

    setattr(ahealth_check, MARK, True)
    return ahealth_check


def install() -> bool:
    """Wrap litellm.ahealth_check (and litellm.main.ahealth_check) in the imported LiteLLM."""
    if not enabled():
        _log("off")
        return False
    import litellm
    import litellm.main

    fields = pricing_fields()
    current = litellm.ahealth_check
    wrapped = guard(current, fields)
    litellm.ahealth_check = wrapped
    if litellm.main.ahealth_check is current:
        litellm.main.ahealth_check = wrapped
    elif not getattr(litellm.main.ahealth_check, MARK, False):
        litellm.main.ahealth_check = guard(litellm.main.ahealth_check, fields)
    if wrapped is not current:
        _log(f"health checks run without the deployment's own prices ({len(fields)} price fields)")
    return True


_GUARD = threading.local()


class _Finder(importlib.abc.MetaPathFinder):
    """Runs install() right after proxy_server executes. Delegates only to finders AFTER itself and
    refuses re-entry, so it chains with the body cap's, the UI hardening's and woow_chatgpt's finders in
    any order and every hook runs exactly once (same pattern as woow_body_limit)."""

    def find_spec(self, fullname, path, target=None):
        if fullname != PROXY_TARGET or getattr(_GUARD, "busy", False):
            return None
        _GUARD.busy = True
        try:
            try:
                rest = sys.meta_path[sys.meta_path.index(self) + 1:]
            except ValueError:
                return None
            for finder in rest:
                if not hasattr(finder, "find_spec"):
                    continue
                spec = finder.find_spec(fullname, path, target)
                if spec is not None and spec.loader is not None:
                    break
            else:
                return None
        finally:
            _GUARD.busy = False
        original_exec = spec.loader.exec_module

        def exec_module(module):
            original_exec(module)
            try:
                install()
            except Exception as exc:  # noqa: BLE001 -- never stop LiteLLM from starting
                _log(f"ERROR guard NOT installed: {exc!r}")

        spec.loader.exec_module = exec_module
        return spec


def install_import_hook() -> None:
    if PROXY_TARGET in sys.modules:
        install()
        return
    if not any(isinstance(f, _Finder) for f in sys.meta_path):
        sys.meta_path.insert(0, _Finder())
