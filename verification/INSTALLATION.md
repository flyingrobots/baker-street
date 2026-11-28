# Examine the maintained installation

The installation profiles govern `scripts/install.py`, `scripts/install_paths.py`,
`scripts/release_payload.py`, the named installation tests, and
`check_install_coverage.py` and `check_install_exceptions.py`. The type profile
names thirteen files. The older release
builder retains its existing source conventions; this amendment shares its
payload reader and preserves its archive bytes for unchanged selected inputs.
It does not pronounce the whole repository compliant with a new standard.

Use the prepared verification environment with Python `3.13.15`, Ruff `0.16.9`,
Pyright `1.1.407` and Coverage.py `7.11.0`. The installation command itself requires
Python `3.10` or later and the documented POSIX operations. Tool preparation is a
separate operation using the hashed `requirements.txt`; tests install nothing.

The hashes admit the Python distribution files, not every runtime they may use.
Node.js is not pinned by `requirements.txt`. The installed `pyright` wrapper
version `1.1.407` ordinarily selects its bundled Pyright code, whose bytes are
included in the admitted Python distribution. Its `node.py` selects an available
`nodejs_wheel`, then a host Node installation, and otherwise provisions Node
through `nodeenv`. Those external runtime bytes are not covered by these hashes.
If the bundled code is absent, disabled, or a different version is requested,
`_utils.py` can instead obtain Pyright through `npm install`; those downloads
likewise fall outside the Python hash check. The CI job therefore relies on its
runner's Node installation and the wrapper's selection rules. This is a retained
trust boundary, not a claim of a fully hash-pinned toolchain.

From the repository root:

```sh
ruff format --check --config verification/install-ruff.toml .
ruff check --config verification/install-ruff.toml .
pyright --project verification/install-pyrightconfig.json
python -m verification.check_install_exceptions
make test
python3 -O -m unittest discover -s tests -p 'test_install*.py'
```

The CI job measures the complete three-module installation component, including
one actual command invocation, and measures both installation admission modules
as a separate component. The reused correspondence primitives remain covered by
the preference-quality job.
It combines the separate process measurements before producing the report.
`python3 -m verification.check_install_coverage REPORT` requires exact source
inventories, nonempty modules, no exclusions, and separate statement and branch
floors of 95 percent in each group. Integer comparisons prevent rounding from
concealing a deficiency. These measurements and fixed refusal trials establish
the stated obligations; they do not establish general correctness or authenticate
an arbitrarily supplied report. CI retains its actual producer report for seven days.

`install-exceptions.json` records one diagnostic per exception: the fixed process
call in the owned fixture helper and the named `unittest` assertion and exception
contexts. The process exception uses the prescribed preceding identified reason.
The named framework exceptions retain every other source rule. Their pending
approver fields confer no approval; the required PR examination must assess them.
CI rejects missing, orphaned, duplicate or expired records through
`python -m verification.check_install_exceptions`. It checks source and profile
correspondence, required reasons and the prescribed suppression form. The type
profile must retain the prescribed strict settings and exact source inventory;
changing those settings requires a corresponding reviewed admission amendment. It reuses
the repository-only preference admission primitives; review still decides whether
each exception is justified. The command requires Python 3.13 and is not installed
with the skill.

The complete parsed Ruff settings are bound to `RUFF_PROFILE_SHA256` in the
admission command. This includes source selection, diagnostic selection and
framework allowances; an exclusion cannot silently remove a file from the
examination. The digest uses UTF-8 JSON with sorted keys and compact separators.
Comments remain subject to the separate exception-correspondence check. Any
settings amendment requires examination of the changed profile and its new digest.

The locality trial limits each installation source and test file to 300 nonblank,
non-comment physical lines, including docstrings. No locality exception is claimed;
the target remains 200. The source-inventory trials prevent added installation
modules from silently escaping the fixed coverage scope. The installed packet
and case trials assemble synthetic records outside the checkout; they do not
claim that an agent conducted those synthetic investigations.
