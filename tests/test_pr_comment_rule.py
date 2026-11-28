"""The single, amended pull-request comment carried back from the installed hub copy."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def words(path):
    return ' '.join((ROOT / path).read_text(encoding='utf-8').split())


class PullRequestCommentRuleTests(unittest.TestCase):
    def setUp(self):
        self.section = words('SKILL.md').split('## 5.', 1)[1].split('## 6.', 1)[0]

    def test_one_comment_edited_in_place(self):
        self.assertIn('Post exactly one Baker Street comment per pull request.', self.section)
        self.assertIn('edit it in place and never post a second one', self.section)
        self.assertIn('earlier ones, which stay as written', self.section)

    def test_summary_heads_the_comment_and_tracks_the_latest_state(self):
        self.assertIn('The comment opens with a **TL;DR**', self.section)
        self.assertIn('Rewrite the TL;DR on every edit', self.section)

    def test_changelog_table_closes_the_comment(self):
        self.assertIn('ends with a **Changelog** section', self.section)
        self.assertIn('| Timestamp | HEAD SHA | What changed? | Who did it? | Why? |', self.section)
        self.assertIn('Timestamps are UTC', self.section)

    def test_rule_yields_to_explicit_requests_for_separate_testimony(self):
        charter = words('references/charter.md')
        self.assertIn('Honor explicit requests for separate testimony comments.', charter)
        self.assertIn('Unless separate testimony comments are explicitly requested', self.section)


if __name__ == '__main__':
    unittest.main()
