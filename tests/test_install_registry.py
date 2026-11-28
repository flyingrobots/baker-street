"""Examine installation exception admission through its actual command."""

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import NamedTuple
from unittest.mock import patch

from install_fixtures import ROOT, command

from verification.check_install_exceptions import main


class Admission(NamedTuple):
    """The command's observed status and separate streams."""

    returncode: int
    stdout: str
    stderr: str


def admit(root: Path) -> Admission:
    """Exercise command argument parsing and refusal without hiding coverage."""
    output, errors = io.StringIO(), io.StringIO()
    with redirect_stdout(output), redirect_stderr(errors):
        code = main(["--root", str(root)])
    return Admission(code, output.getvalue(), errors.getvalue())


def fixture(root: Path) -> None:
    """Copy the actual selected source and records into an owned directory."""
    paths = [
        *ROOT.glob("tests/*install*.py"),
        ROOT / "scripts/install.py",
        ROOT / "scripts/install_paths.py",
        ROOT / "scripts/release_payload.py",
        ROOT / "verification/check_install_coverage.py",
        ROOT / "verification/check_install_exceptions.py",
        ROOT / "verification/install-exceptions.json",
        ROOT / "verification/install-ruff.toml",
        ROOT / "verification/install-pyrightconfig.json",
    ]
    for source in paths:
        if source.exists():
            destination = root / source.relative_to(ROOT)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)


@unittest.skipUnless(
    sys.version_info >= (3, 13), "Repository admission requires Python 3.13"
)
class InstallRegistryTests(unittest.TestCase):
    """Actual records pass; missing, stale and malformed allowances refuse."""

    def test_actual_registry_is_admitted(self) -> None:
        """The complete current registry must pass the same command used by CI."""
        result = command(
            [sys.executable, "-m", "verification.check_install_exceptions"], ROOT
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"exceptions": 11})
        self.assertEqual(admit(ROOT).returncode, 0)

    def test_invalid_registry_records_are_refused(self) -> None:
        """Each mandated registry defect must prevent an admission result."""
        for defect in ("missing", "duplicate", "expired", "orphan", "reason"):
            with (
                self.subTest(defect=defect),
                tempfile.TemporaryDirectory() as temporary,
            ):
                root = Path(temporary)
                fixture(root)
                path = root / "verification/install-exceptions.json"
                document = json.loads(path.read_text(encoding="utf-8"))
                if defect == "missing":
                    document["entries"] = [
                        entry
                        for entry in document["entries"]
                        if entry["diagnostic"] != "S603"
                    ]
                elif defect == "duplicate":
                    document["entries"].append(document["entries"][0])
                elif defect == "expired":
                    document["expires"] = "2000-01-01"
                elif defect == "orphan":
                    unused = dict(document["entries"][0])
                    unused.update(
                        id="INSTALL-UNUSED",
                        diagnostic="S603",
                        path="scripts/install.py",
                        symbols=["main"],
                    )
                    document["entries"].append(unused)
                else:
                    document["entries"][0]["reason"] = ""
                path.write_text(json.dumps(document), encoding="utf-8")
                result = admit(root)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn("Installation exceptions refused:", result.stderr)

    def test_unregistered_source_and_profile_waivers_are_refused(self) -> None:
        """The command must consult both source annotations and the actual profile."""
        for defect in ("inline", "preceding", "profile", "conflicting"):
            with (
                self.subTest(defect=defect),
                tempfile.TemporaryDirectory() as temporary,
            ):
                root = Path(temporary)
                fixture(root)
                path = root / "tests/install_fixtures.py"
                source = path.read_text(encoding="utf-8")
                if defect == "inline":
                    path.write_text(
                        source.replace("# noqa: S603", "# noqa"), encoding="utf-8"
                    )
                elif defect == "preceding":
                    path.write_text(
                        source.replace(
                            "# policy-exception: INSTALL-FIXTURE-COMMAND -- Fixed commands and owned fixture paths.",
                            "# Fixed commands.",
                        ),
                        encoding="utf-8",
                    )
                elif defect == "conflicting":
                    path.write_text(
                        source.replace(
                            "INSTALL-FIXTURE-COMMAND", "INSTALL-COMMAND-PT009"
                        ),
                        encoding="utf-8",
                    )
                else:
                    path = root / "verification/install-ruff.toml"
                    path.write_text(
                        path.read_text(encoding="utf-8").replace(
                            "[lint]\n", '[lint]\nignore = ["S603"]\n'
                        ),
                        encoding="utf-8",
                    )
                result = admit(root)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn("Installation exceptions refused:", result.stderr)

    def test_unsupported_interpreter_is_refused_before_admission(self) -> None:
        """Repository tooling must not silently claim an unsupported interpreter."""
        with patch("verification.check_install_exceptions.sys.version_info", (3, 10)):
            result = admit(ROOT)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("require Python 3.13", result.stderr)

    def test_type_profile_cannot_weaken_the_selected_examination(self) -> None:
        """Diagnostic overrides and omitted source cannot silently weaken typing."""
        for field, value in (
            ("reportAssignmentType", "none"),
            ("typeCheckingMode", "off"),
            ("ignore", ["../scripts"]),
            ("include", []),
            ("include", ["../scripts/install.py"]),
            ("executionEnvironments", [{"root": "..", "reportReturnType": False}]),
        ):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                fixture(root)
                path = root / "verification/install-pyrightconfig.json"
                document = json.loads(path.read_text(encoding="utf-8"))
                document[field] = value
                path.write_text(json.dumps(document), encoding="utf-8")
                result = admit(root)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn("Installation exceptions refused:", result.stderr)

    def test_lint_profile_cannot_omit_source_or_weaken_diagnostics(self) -> None:
        """Effective exclusions and reduced selection must prevent admission."""
        for before, after in (
            ("[lint]\n", '[lint]\nexclude = ["scripts/install.py"]\n'),
            (
                'target-version = "py310"',
                'exclude = ["scripts/install.py"]\ntarget-version = "py310"',
            ),
            (
                'target-version = "py310"',
                'extend-exclude = ["scripts/install.py"]\ntarget-version = "py310"',
            ),
            ('"N", "S", "BLE"', '"N", "BLE"'),
            ('"scripts/install.py", ', ""),
        ):
            with self.subTest(after=after), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                fixture(root)
                path = root / "verification/install-ruff.toml"
                original = path.read_text(encoding="utf-8")
                self.assertIn(before, original)
                path.write_text(original.replace(before, after), encoding="utf-8")
                result = admit(root)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn("Installation exceptions refused:", result.stderr)

    def test_ci_invokes_the_registry_admission(self) -> None:
        """The installation job must run the gate whose refusal trials are maintained."""
        job = (
            (ROOT / ".github/workflows/ci.yml")
            .read_text(encoding="utf-8")
            .split("  installation-quality:\n", 1)[1]
        )
        self.assertIn(
            "        run: python -m verification.check_install_exceptions\n", job
        )
        guide = (ROOT / "verification/INSTALLATION.md").read_text(encoding="utf-8")
        self.assertIn(
            "CI rejects missing, orphaned, duplicate or expired records", guide
        )
