"""Admit the installation profile's exception records without granting approval."""

import argparse
import json
import sys
import tokenize
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

from verification.preference_exceptions import configured_exceptions, registry_records
from verification.preference_proofs import (
    PreferenceCheckError,
    load_json,
    mapping,
    read_text,
    strings,
)
from verification.preference_suppressions import source_exceptions

TYPE_PROFILE = {
    "extraPaths": [".."],
    "typeCheckingMode": "strict",
    "pythonVersion": "3.10",
    "reportImportCycles": "error",
    "reportImplicitOverride": "error",
    "enableTypeIgnoreComments": False,
    "executionEnvironments": [
        {"root": "../tests", "pythonVersion": "3.10"},
        {"root": "../scripts", "pythonVersion": "3.10"},
        {
            "root": "../verification/check_install_exceptions.py",
            "pythonVersion": "3.13",
        },
    ],
}


def check_type_profile(root: Path, sources: dict[str, str]) -> None:
    """Require the prescribed strict settings and every selected source file."""
    profile = mapping(load_json(root / "verification/install-pyrightconfig.json"))
    included = strings(profile.pop("include", None))
    if set(included) != {"../" + name for name in sources}:
        raise PreferenceCheckError("type_profile_inventory")
    if json.dumps(profile, sort_keys=True) != json.dumps(TYPE_PROFILE, sort_keys=True):
        raise PreferenceCheckError("type_profile_settings")


class Arguments(argparse.Namespace):
    """Declare the owned source root supplied to the repository-only command."""

    root: Path


def examine(root: Path) -> int:
    """Reconcile the exact selected installation source and profile allowances."""
    import tomllib

    paths = {
        *root.glob("tests/*install*.py"),
        root / "scripts/install.py",
        root / "scripts/install_paths.py",
        root / "scripts/release_payload.py",
        root / "verification/check_install_coverage.py",
        root / "verification/check_install_exceptions.py",
    }
    sources = {path.relative_to(root).as_posix(): read_text(path) for path in paths}
    check_type_profile(root, sources)
    records = registry_records(
        load_json(root / "verification/install-exceptions.json"),
        sources,
        datetime.now(timezone.utc).date(),
    )
    config_source = read_text(root / "verification/install-ruff.toml")
    configured = configured_exceptions(
        tomllib.loads(config_source), config_source, sources, records
    )
    observed = source_exceptions(sources)
    if set(observed) & set(configured):
        raise PreferenceCheckError("duplicate_suppression_identity")
    if records != {**observed, **configured}:
        raise PreferenceCheckError("missing_or_orphaned_exception")
    return len(records)


def main(argv: Sequence[str] | None = None) -> int:
    """Report the admitted count or refuse with status two and no success output."""
    if sys.version_info < (3, 13):
        sys.stderr.write("Installation exception checks require Python 3.13.\n")
        return 2
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parents[1]
    )
    args = parser.parse_args(argv, namespace=Arguments())
    try:
        count = examine(args.root)
    except (OSError, ValueError, TypeError, SyntaxError, tokenize.TokenError) as error:
        sys.stderr.write(f"Installation exceptions refused: {error}.\n")
        return 2
    sys.stdout.write(json.dumps({"exceptions": count}) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
