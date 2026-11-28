"""Keep installation workflow expressions within their supported GitHub contexts."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class InstallWorkflowTests(unittest.TestCase):
    """Examine workflow and job environment mappings and installation directions."""

    def test_tool_preparation_records_the_runtime_trust_boundary(self) -> None:
        """Hash-checked Python packages do not pin the external Node runtime."""
        guide = (ROOT / "verification/INSTALLATION.md").read_text(encoding="utf-8")
        self.assertIn("Node.js is not pinned by `requirements.txt`", guide)
        self.assertIn("bundled Pyright", guide)
        workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertNotIn("Prepare the pinned examination tools", workflow)

    def test_download_instructions_require_checksum_verification(self) -> None:
        """Verify the named archive before the reader proceeds to its use."""
        source = (ROOT / "docs/INSTALL.md").read_text(encoding="utf-8")
        section = source.split("## Download a pinned skill package\n", 1)[1]
        section = section.split("\n## ", 1)[0]
        self.assertIn("shasum -a 256 -c SHA256SUMS", section)
        self.assertNotIn("download and extraction instructions", section)

    def test_workflow_and_job_environments_refuse_the_runner_context(self) -> None:
        """GitHub rejects runner expressions before jobs exist at this scope."""
        source = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        env_indent: int | None = None
        for line in source.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            indentation = len(line) - len(line.lstrip())
            if env_indent is not None and indentation <= env_indent:
                env_indent = None
            if line.strip() == "env:" and indentation in {0, 4}:
                env_indent = indentation
            elif env_indent is not None:
                with self.subTest(line=line):
                    self.assertNotRegex(line, r"\$\{\{[^}]*\brunner\.")
