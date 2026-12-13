#!/bin/sh
# Reset is disabled since 0.1.22. Test the no-effect/unknown boundary with fake
# paths and fake curl; the prior one-shot acceptance remains an unmet contract.
# Since 0.1.23 also the acknowledge_reset_receipt rename-and-keep (synthetic).
set -eu
repo=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd -P)
python3 -B "$repo/experiments/reset-safety/test_product_guard.py"
python3 -B "$repo/experiments/reset-safety/test_writer_contract.py"
python3 -B "$repo/experiments/reset-safety/test_final_guard.py"
python3 -B "$repo/experiments/reset-safety/test_acknowledge.py"
# Needs strace with ptrace; reported as skipped, with the reason, when unavailable.
python3 -B "$repo/experiments/reset-safety/test_receipt_eio.py"
exec python3 -B "$repo/experiments/reset-safety/test_receipt_probe_unit.py"
