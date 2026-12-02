"""The rule for posting a review to a pull request: report comment, role comments, evidence branch."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def words(path):
    return ' '.join((ROOT / path).read_text(encoding='utf-8').split())


class PullRequestCommentRuleTests(unittest.TestCase):
    def setUp(self):
        self.section = words('SKILL.md').split('## 5.', 1)[1].split('## 6.', 1)[0]

    def test_investigator_filing_example_archives_the_report(self):
        self.assertIn('--role moriarty --archive-only', self.section)

    def test_every_report_is_filed_with_the_script(self):
        self.assertIn('File every report with `scripts/file_report.py`', self.section)
        self.assertIn('[Report filer](scripts/file_report.py)', words('SKILL.md'))

    def test_one_report_comment_and_one_comment_per_testifying_role(self):
        self.assertIn('one top-level case comment', self.section)
        self.assertIn('one formal review per examination', self.section)
        self.assertIn('Archive the investigators’ papers and link them from the case', self.section)

    def test_reports_and_evidence_live_on_an_orphan_evidence_branch(self):
        self.assertIn('`baker-street/pr-<N>`', self.section)
        self.assertIn('an orphan branch that is never merged', self.section)
        self.assertIn('probes, inputs, commands, outputs and any tests Moriarty writes', self.section)

    def test_summary_heads_every_comment_and_tracks_the_latest_state(self):
        self.assertIn('opens with a **TL;DR**', self.section)
        self.assertIn('When an investigator comment is separately authorised', self.section)
        self.assertIn('Rewrite the TL;DR on every edit', self.section)

    def test_case_examination_and_formal_submission_are_distinguished(self):
        guide = words('references/public-case-post.md')
        self.assertIn('It reads GitHub and inspects the archive in temporary Git storage', guide)
        self.assertIn('The GitHub review state records its formal submission', guide)

    def test_changelog_table_closes_every_comment(self):
        self.assertIn('ends with a **Changelog** section', self.section)
        self.assertIn('| Timestamp | HEAD SHA | What changed? | Who did it? | Why? |', self.section)
        self.assertIn('Timestamps are UTC', self.section)

    def test_post_pr_authorizes_the_evidence_branch_and_nothing_else(self):
        charter = words('references/charter.md')
        self.assertIn('push the evidence branch `baker-street/pr-<N>`', charter)
        self.assertIn('never another branch and never a force push', charter)
        self.assertIn("a formal review with any checked inline findings", charter)

    def test_public_report_form_points_to_the_filer(self):
        records = words('references/records.md')
        self.assertIn('file each report with `scripts/file_report.py`', records)


class PullRequestPostingRepairTests(unittest.TestCase):
    """Repairs W-R-5, W-R-7, W-R-8 and W-R-9 of case BS-2026-11-27-PR39-R1."""

    def setUp(self):
        self.section = words('SKILL.md').split('## 5.', 1)[1].split('## 6.', 1)[0]

    def test_the_superseded_details_rule_is_gone(self):
        self.assertNotIn('ordinarily include the reports actually produced in separate `<details>` sections', self.section)

    def test_the_branch_is_public_and_the_scan_only_a_backstop(self):
        self.assertIn('The evidence branch is as visible as the repository', self.section)
        self.assertIn('deleting the branch later does not recall copies already fetched', self.section)
        self.assertIn('Withhold private material', self.section)
        self.assertIn('the scan is a backstop for common forms, not the privacy check', self.section)
        self.assertIn('backstop', words('README.md'))

    def test_two_reports_of_one_role_in_a_round_take_labels(self):
        self.assertIn('`--label first`', self.section)
        self.assertIn('`--label repairs`', self.section)

    def test_the_report_comment_records_each_round_and_links_every_report(self):
        public_form = words('references/public-case-post.md')
        self.assertIn('keep each prior verdict and changelog row', public_form)
        self.assertIn('a review entry from every changelog row', public_form)
        self.assertIn("the investigators’ papers before its `report`", self.section)
        records = words('references/records.md')
        self.assertIn('links every round\'s investigator papers and checks', records)

    def test_archive_roles_are_named_as_the_filer_accepts_them(self):
        self.assertIn('`checker`, `blind_pass` and `case`', self.section)

    def test_requirements_recovery_and_the_route_without_push_access(self):
        self.assertIn('Without push access', self.section)
        self.assertIn('run the same command again', self.section)
        install = words('docs/INSTALL.md')
        self.assertIn('an authenticated GitHub CLI (`gh`)', install)
        self.assertIn('push access to the pull request', install)

    def test_the_charter_permits_editing_only_the_agencys_own_comments(self):
        charter = words('references/charter.md')
        self.assertIn("except the Agency's own comments (those written by the filing account and carrying a "
                      "Baker Street marker), which `--post-pr` edits in place", charter)
        records = words('references/records.md')
        self.assertIn('private probes are withheld and named', records)



class PullRequestPostingRecheckTests(unittest.TestCase):
    """Rule text required by the round-1 recheck and Watson's round-2 reading."""

    def setUp(self):
        self.section = words('SKILL.md').split('## 5.', 1)[1].split('## 6.', 1)[0]

    def test_a_foreign_marked_comment_stops_the_filing(self):
        self.assertIn("refuses before pushing when another account's comment carries the role's marker", self.section)
        self.assertIn('a maintainer must delete that comment or edit out its marker', self.section)
        self.assertNotIn('hide or delete that comment', self.section)
        self.assertIn("File all of a review's reports from one account", self.section)

    def test_the_charter_authorizes_the_hand_route(self):
        charter = words('references/charter.md')
        self.assertIn('or, without push access, the case and formal review filed by hand', charter)

    def test_the_manual_route_keeps_one_comment_per_role_within_the_limit(self):
        self.assertIn('File the case and formal review by hand if authorised', self.section)
        self.assertIn('Retain the full report in the case store', self.section)
        self.assertNotIn('post the report comment by hand with the reports in separate `<details>` sections', self.section)

    def test_filing_order_and_the_papers_for_report_and_case(self):
        self.assertIn('File the round\'s `checker`, `blind_pass` and `case` reports and the investigators’ papers before its `report`', self.section)
        self.assertIn('the current findings and repairs under `--role report --case-post`', self.section)
        self.assertIn('the full case file under `--role case`', self.section)

    def test_filings_for_one_pull_request_run_one_at_a_time(self):
        self.assertIn('Run one filing at a time for a pull request', self.section)
        self.assertIn('GitHub offers no conditional edit', self.section)

    def test_the_install_guide_names_the_commit_identity(self):
        install = words('docs/INSTALL.md')
        self.assertIn('`user.name` and `user.email`', install)
        self.assertIn('that identity is published with the branch', install)
        self.assertIn('file the case comment and formal review by hand', install)

    def test_the_refusal_list_names_special_files_and_a_lost_changelog(self):
        self.assertIn('a file that is not a regular file (a FIFO, socket or device)', self.section)
        self.assertIn('an existing comment that has lost its Changelog marker', self.section)

    def test_the_source_copy_names_left_out_are_stated(self):
        self.assertIn('`.git`, `node_modules`, `copy`, `base-copy`, `tree-*` and `subject`', self.section)

if __name__ == '__main__':
    unittest.main()
