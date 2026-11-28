"""Retain the outstanding report-filing review witnesses."""

import contextlib
import io
import unittest

from test_file_report import HEAD, ROOT, file_report


class ReportFilingRepairTests(unittest.TestCase):
    """Validate public inputs before they can become published metadata."""

    def test_repository_argument_requires_an_owner_and_name(self):
        for repository in ("/home/bob/notes", r"C:\Users\bob", "-Users-bob-", "owner", "owner/repo/extra", "owner/.."):
            with self.subTest(repository=repository):
                arguments = ["--repo=" + repository, "--pr", "7", "--role", "case", "--round", "1",
                             "--head", HEAD, "--report", "unused.md", "--who", "examiner", "--why", "review"]
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as refused:
                    file_report.parse(arguments)
                self.assertEqual(refused.exception.code, 2)

    def test_instructions_distinguish_a_late_comment_refusal(self):
        section = " ".join((ROOT / "SKILL.md").read_text().split())
        self.assertIn("A hand edit during filing can cause a refusal after the evidence has been pushed", section)

    def test_lost_register_instructions_restore_the_original_rows(self):
        section = " ".join((ROOT / "SKILL.md").read_text().split())
        self.assertIn("`<!-- baker-street:changelog -->`", section)
        self.assertIn("Restore the original marker and every original row from the comment's edit history", section)
        self.assertIn("an empty replacement table would discard the earlier account", section)
