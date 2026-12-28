"""WOOW — count the input of a request whose ``tool_choice`` is not OpenAI's function shape (F2 2026-12-25).

Budget reservation (``litellm/proxy/spend_tracking/budget_reservation.py``) estimates every request
before it runs. It counts the input with ``input_tokens.count_input_tokens_for_model``, which calls
``litellm.token_counter(messages, tools, tool_choice)``. In LiteLLM 1.104.0
``token_counter._count_extra`` reads ``tool_choice["function"]["name"]`` from every dict
``tool_choice``, so a dict of any other shape raises ``KeyError``:

* Anthropic Messages: ``{"type": "auto"}``, ``{"type": "any"}``, ``{"type": "tool", "name": ...}``
  (``/v1/messages``, and New API's Anthropic-type channels that forward Claude requests natively);
* OpenAI's newer chat shapes: ``{"type": "allowed_tools", ...}``, ``{"type": "custom", ...}``.

``count_input_tokens_for_model`` only falls back on ``ValueError``, so it returns ``None``. The
estimate then takes the model's whole ``max_input_tokens`` as the input. Measured on svc203-stg
(2026-12-25, F2): a 48-token Claude request became 1,000,000 input tokens — US$2.02048 for
``sonnet``, US$4.04096 for ``opus`` — so every key with less budget left got
``429 budget_exceeded``, whatever ``max_tokens`` said.

This module wraps ``count_input_tokens_for_model``: when the original returns ``None`` and the
request has a dict ``tool_choice``, it counts the request again without ``tool_choice`` and adds
the tokens of the ``tool_choice`` JSON text (a small over-count, never an under-count). Every other
result is returned unchanged; an error in the fallback returns ``None`` as before.

Seam: installed right after ``litellm.proxy.spend_tracking.input_tokens`` executes, so
``budget_reservation``'s own ``from ... import count_input_tokens_for_model`` binds the wrapper.
A module that is already loaded is patched in place (``input_tokens`` and ``budget_reservation``).
On unless ``WOOW_BUDGET_TOOL_CHOICE_COUNT`` is 0/false/no/off. Start-up line:
``woow budget-count: on (...)``. A failure never stops the proxy.
"""

from __future__ import annotations

import importlib.abc
import json
import os
import sys
import threading
from collections.abc import Mapping

TARGET = "litellm.proxy.spend_tracking.input_tokens"
RESERVATION = "litellm.proxy.spend_tracking.budget_reservation"
ENV = "WOOW_BUDGET_TOOL_CHOICE_COUNT"
_GUARD = threading.local()
_LOGGED: set = set()


def _log(msg: str) -> None:
    print(f"woow budget-count: {msg}", file=sys.stderr, flush=True)


def enabled() -> bool:
    return os.environ.get(ENV, "true").strip().lower() not in ("0", "false", "no", "off")


def tool_choice_text(tool_choice) -> str:
    return json.dumps(tool_choice, ensure_ascii=False, sort_keys=True, default=str)


def wrap(original):
    """The wrapped counter (idempotent: an already wrapped function is returned as it is)."""
    if getattr(original, "_woow_budget_count", False):
        return original

    def count_input_tokens_for_model(request_body, model):
        tokens = original(request_body, model)
        if tokens is not None:
            return tokens
        try:
            if not isinstance(request_body, Mapping) or "messages" not in request_body:
                return None
            tool_choice = request_body.get("tool_choice")
            if not isinstance(tool_choice, Mapping):
                return None
            without = {k: v for k, v in request_body.items() if k != "tool_choice"}
            base = original(without, model)
            if base is None:
                return None
            import litellm

            return base + litellm.token_counter(model=model, text=tool_choice_text(tool_choice))
        except Exception as exc:  # noqa: BLE001 -- the estimate falls back as before
            if "fallback" not in _LOGGED:
                _LOGGED.add("fallback")
                _log(f"ERROR counting without tool_choice: {exc!r} (estimate falls back to max_input_tokens)")
            return None

    count_input_tokens_for_model._woow_budget_count = True
    count_input_tokens_for_model.__wrapped__ = original
    count_input_tokens_for_model.__name__ = getattr(original, "__name__", "count_input_tokens_for_model")
    count_input_tokens_for_model.__doc__ = getattr(original, "__doc__", None)
    return count_input_tokens_for_model


def install() -> str:
    if not enabled():
        return "off"
    module = sys.modules.get(TARGET)
    if module is None:
        import importlib

        module = importlib.import_module(TARGET)
    original = module.count_input_tokens_for_model
    already = getattr(original, "_woow_budget_count", False)
    wrapped = wrap(original)
    module.count_input_tokens_for_model = wrapped
    reservation = sys.modules.get(RESERVATION)
    if reservation is not None and hasattr(reservation, "count_input_tokens_for_model"):
        bound = reservation.count_input_tokens_for_model
        unwrapped = getattr(wrapped, "__wrapped__", None)
        reservation.count_input_tokens_for_model = wrapped if bound in (original, unwrapped) else wrap(bound)
    if already:
        return "already on"
    msg = "on (budget estimate counts a request whose dict tool_choice LiteLLM's token_counter rejects)"
    _log(msg)
    return msg


class _Finder(importlib.abc.MetaPathFinder):
    """Runs install() right after input_tokens executes; delegates only to finders after itself and
    refuses re-entry (same pattern as woow_member_mask / woow_health_pricing)."""

    def find_spec(self, fullname, path, target=None):
        if fullname != TARGET or getattr(_GUARD, "busy", False):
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
                if not getattr(module.count_input_tokens_for_model, "_woow_budget_count", False):
                    module.count_input_tokens_for_model = wrap(module.count_input_tokens_for_model)
                    _log("on (budget estimate counts a request whose dict tool_choice LiteLLM's "
                         "token_counter rejects)")
            except Exception as exc:  # noqa: BLE001 -- never stop LiteLLM from starting
                _log(f"ERROR NOT installed: {exc!r}")

        spec.loader.exec_module = exec_module
        return spec


def install_import_hook() -> None:
    if not enabled():
        _log("off (WOOW_BUDGET_TOOL_CHOICE_COUNT)")
        return
    if TARGET in sys.modules:
        install()
        return
    if not any(isinstance(f, _Finder) for f in sys.meta_path):
        sys.meta_path.insert(0, _Finder())
