"""The rule for posting a review to a pull request: report comment, role comments, evidence branch."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def words(path):
    return ' '.join((ROOT / path).read_text(encoding='utf-8').split())


class PullRequestCommentRuleTests(unittest.TestCase):
    def setUp(self):
        self.section = words('SKILL.md').split('## 5.', 1)[1].split('## 6.', 1)[0]

    def test_every_report_is_filed_with_the_script(self):
        self.assertIn('File every report with `scripts/file_report.py`', self.section)
        self.assertIn('[Report filer](scripts/file_report.py)', words('SKILL.md'))

    def test_one_report_comment_and_one_comment_per_testifying_role(self):
        self.assertIn('one top-level report comment', self.section)
        self.assertIn('one comment for each of Holmes, Watson and Moriarty that has testified', self.section)
        self.assertIn('edited in place and never posted twice', self.section)

    def test_reports_and_evidence_live_on_an_orphan_evidence_branch(self):
        self.assertIn('`baker-street/pr-<N>`', self.section)
        self.assertIn('an orphan branch that is never merged', self.section)
        self.assertIn('probes, inputs, commands, outputs and any tests Moriarty writes', self.section)

    def test_summary_heads_every_comment_and_tracks_the_latest_state(self):
        self.assertIn('opens with a **TL;DR**', self.section)
        self.assertIn('Rewrite the TL;DR on every edit', self.section)

    def test_changelog_table_closes_every_comment(self):
        self.assertIn('ends with a **Changelog** section', self.section)
        self.assertIn('| Timestamp | HEAD SHA | What changed? | Who did it? | Why? |', self.section)
        self.assertIn('Timestamps are UTC', self.section)

    def test_post_pr_authorizes_the_evidence_branch_and_nothing_else(self):
        charter = words('references/charter.md')
        self.assertIn('push the evidence branch `baker-street/pr-<N>`', charter)
        self.assertIn('never another branch and never a force push', charter)
        self.assertIn("Give each testifying role its own comment", charter)

    def test_public_report_form_points_to_the_filer(self):
        records = words('references/records.md')
        self.assertIn('file each report with `scripts/file_report.py`', records)


if __name__ == '__main__':
    unittest.main()
