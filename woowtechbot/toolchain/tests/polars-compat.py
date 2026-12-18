import importlib.metadata as metadata
import os
import platform
import warnings

assert not os.environ.get('POLARS_SKIP_CPU_CHECK'), 'CPU checks must remain enabled'
assert os.environ.get('POLARS_FORCE_PKG') == 'compat'
import polars as pl
from polars import _cpu_check as cpu
from _polars_runtime_compat import BUILD_FEATURE_FLAGS as compat_flags
from _polars_runtime_32 import BUILD_FEATURE_FLAGS as standard_flags

assert metadata.version('polars') == metadata.version('polars-runtime-32') == metadata.version('polars-runtime-compat') == '1.44.2'
assert cpu.get_runtime_repr() == 'rtcompat', cpu.get_runtime_repr()
assert pl.DataFrame({'x': [1, 2, 3]}).select(pl.col('x').sum()).item() == 6

if platform.machine().lower() not in ('x86_64', 'amd64'):
    # The AVX simulation below is about x86 feature flags; the runtime selection and DataFrame checks above are not.
    print('rtcompat selected; DataFrame check passed (x86 AVX simulation skipped on ' + platform.machine() + ')')
    raise SystemExit(0)
# Simulate a CPU with the compat baseline but no AVX/AVX2. This tests the
# Python feature-check path, not actual instruction execution on such a CPU.
compat = {flag.lstrip('+') for flag in compat_flags.split(',') if flag.startswith('+')}
assert 'avx' not in compat and 'avx2' not in compat
all_flags = {flag.lstrip('+') for flag in (standard_flags + ',' + compat_flags).split(',') if flag.startswith('+')}
cpu._read_cpu_flags = lambda: {flag: flag in compat for flag in all_flags}
with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter('always')
    cpu.check_cpu_flags(standard_flags)
    assert any('avx' in str(w.message).lower() for w in caught), caught
with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter('always')
    cpu.check_cpu_flags(compat_flags)
    assert not caught, caught
print('rtcompat selected; DataFrame and simulated CPU checks passed')
