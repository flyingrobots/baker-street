"""Retain the outstanding report-filing review witnesses."""

import contextlib
import io
import json
import os
import subprocess
import unittest
from urllib.parse import quote, unquote, urlsplit

import test_file_report as filer_fixtures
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

    def test_filing_example_passes_the_reviewed_head_without_shell_redirection(self):
        text = (ROOT / 'SKILL.md').read_text()
        example = text.split('python3 scripts/file_report.py --repo OWNER/REPO', 1)[1].split('```', 1)[0]
        command = 'python3 scripts/file_report.py --repo OWNER/REPO' + example
        result = subprocess.run(['bash', '-c', 'python3() { printf "%s\\n" "$@"; }\n' + command],
                                env={**os.environ, 'REVIEWED_HEAD': HEAD}, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        arguments = result.stdout.splitlines()
        self.assertEqual(arguments[arguments.index('--head') + 1], HEAD)

    def test_lost_register_instructions_restore_the_original_rows(self):
        section = " ".join((ROOT / "SKILL.md").read_text().split())
        self.assertIn("`<!-- baker-street:changelog -->`", section)
        self.assertIn("Restore the original marker and every original row from the comment's edit history", section)
        self.assertIn("an empty replacement table would discard the earlier account", section)

    def test_manual_posting_is_permitted_when_push_authority_is_withheld(self):
        charter = " ".join((ROOT / "references/charter.md").read_text().split())
        self.assertIn("If posting is authorised but pushing is not, post the same comments by hand without a push", charter)

    def test_download_instructions_name_the_published_package(self):
        for name in ("README.md", "docs/INSTALL.md"):
            with self.subTest(name=name):
                text = (ROOT / name).read_text()
                self.assertIn("releases/tag/v3.4.0", text)
                self.assertNotIn("releases/tag/v3.3.2", text)
        self.assertIn("v3.4.0 skill package", (ROOT / "README.md").read_text())
        guide = " ".join((ROOT / "docs/INSTALL.md").read_text().split())
        self.assertIn("The report filer requires an installed or reviewed copy", guide)


class ReportFilingIntegrationRepairs(unittest.TestCase):
    """Exercise the filer against a disposable remote and the owned comment fake."""

    def setUp(self):
        self.fixture = filer_fixtures.FilerEndToEndTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)

    def test_rehearsal_refuses_to_replace_a_filed_report(self):
        first = self.fixture.run_filer()
        self.assertEqual(first.returncode, 0, first.stderr)
        before = self.fixture.comments()
        self.fixture.report.write_text("A different account.\n")
        preview = self.fixture.run_filer("--dry-run")
        self.assertEqual(preview.returncode, 2, preview.stdout + preview.stderr)
        self.assertIn("already filed", preview.stderr)
        self.assertEqual(self.fixture.comments(), before)

    def test_receipts_do_not_prevent_a_near_limit_report_from_using_its_link(self):
        self.fixture.report.write_text('x' * 64923)
        result = self.fixture.run_filer()
        self.assertEqual(result.returncode, 0, result.stderr)
        body = self.fixture.comments()[0]['body']
        self.assertLess(len(body.encode('utf-8')), file_report.COMMENT_LIMIT)
        self.assertIn('too long for a comment', body)
        self.assertIn('<!-- baker-street:filing:', body)

    def test_relative_links_follow_each_source_document_and_preserve_fragments(self):
        exhibit = self.fixture.evidence / 'probes' / 'attack.ts'
        note = self.fixture.evidence / 'nested' / 'note.md'
        note.parent.mkdir()
        note.write_text('[Nested](../probes/attack.ts#L1)\n')
        self.fixture.report.write_text('[Relative](evidence/probes/attack.ts#L1)\n')
        result = self.fixture.run_filer()
        self.assertEqual(result.returncode, 0, result.stderr)
        for archived in ('round-1/moriarty.md', 'round-1/evidence/moriarty/nested/note.md'):
            text = filer_fixtures.git('--git-dir', str(self.fixture.remote), 'show', 'baker-street/pr-7:' + archived)
            target = text.split('](', 1)[1].split(')', 1)[0]
            url = urlsplit(target)
            self.assertEqual((url.scheme, url.netloc, url.fragment), ('https', 'github.com', 'L1'))
            path = unquote(url.path.removeprefix('/o/r/blob/baker-street/pr-7/'))
            self.assertEqual(filer_fixtures.git('--git-dir', str(self.fixture.remote), 'show',
                                              'baker-street/pr-7:' + path), exhibit.read_text())
        self.assertIn('https://github.com/o/r/blob/baker-street/pr-7/round-1/evidence/moriarty/probes/attack.ts#L1',
                      self.fixture.comments()[0]['body'])

    def test_hand_amended_history_is_preserved_or_refused_before_publication(self):
        self.assertEqual(self.fixture.run_filer().returncode, 0)
        self.assertEqual(self.fixture.run_filer(round_=2).returncode, 0)
        original = json.loads(self.fixture.store.read_text())
        rows = file_report.parse_changelog(original['comments'][0]['body'])
        first_row = next(line for line in original['comments'][0]['body'].splitlines() if 'Round 1 moriarty report filed' in line)
        for replacement in ('\n' + first_row, 'A handwritten observation.\n' + first_row,
                            first_row.strip('|'), '| an incomplete row |'):
            with self.subTest(replacement=replacement):
                data = json.loads(json.dumps(original))
                data['comments'][0]['body'] = data['comments'][0]['body'].replace(first_row, replacement)
                self.fixture.store.write_text(json.dumps(data))
                before = self.fixture.comments()
                before_ref = filer_fixtures.git('--git-dir', str(self.fixture.remote), 'rev-parse', 'baker-street/pr-7')
                result = self.fixture.run_filer(round_=3)
                if result.returncode == 0:
                    self.assertEqual(file_report.parse_changelog(self.fixture.comments()[0]['body'])[:-1], rows)
                else:
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn('Changelog', result.stderr)
                    self.assertEqual(self.fixture.comments(), before)
                    self.assertEqual(filer_fixtures.git('--git-dir', str(self.fixture.remote), 'rev-parse', 'baker-street/pr-7'), before_ref)

    def test_evidence_citations_retain_their_distinct_archive_paths(self):
        paths = [self.fixture.evidence / name / "result.txt" for name in ("first", "second")]
        for path in paths:
            path.parent.mkdir()
            path.write_text("The observed result.\n")
        self.fixture.report.write_text("First: %s\nSecond: %s\n" % tuple(paths))
        result = self.fixture.run_filer()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = filer_fixtures.git("--git-dir", str(self.fixture.remote), "show", "baker-street/pr-7:round-1/moriarty.md")
        self.assertIn("round-1/evidence/moriarty/first/result.txt", report)
        self.assertIn("round-1/evidence/moriarty/second/result.txt", report)
        self.assertNotIn(str(self.fixture.evidence), report)

    def test_projected_links_reach_archived_exhibits_from_reports_and_comments(self):
        path = self.fixture.evidence / 'probes' / 'an exhibit (#1%).txt'
        path.write_text('An identified exhibit.\n')
        self.fixture.report.write_text('[The exhibit](<%s>)\n[Encoded exhibit](<%s>)\n' % (path, quote(str(path))))
        result = self.fixture.run_filer('--label', 'second inquiry')
        self.assertEqual(result.returncode, 0, result.stderr)
        archive = 'baker-street/pr-7:round-1/moriarty-second inquiry.md'
        report = filer_fixtures.git('--git-dir', str(self.fixture.remote), 'show', archive)
        for text, label in ((text, label) for text in (report, self.fixture.comments()[0]['body'])
                            for label in ('The exhibit', 'Encoded exhibit')):
            target = text.split('[%s](<' % label, 1)[1].split('>)', 1)[0]
            url = urlsplit(target)
            self.assertEqual((url.scheme, url.netloc), ('https', 'github.com'))
            self.assertFalse(url.fragment)
            self.assertNotIn(' ', target)
            prefix = '/o/r/blob/baker-street/pr-7/'
            self.assertTrue(url.path.startswith(prefix), target)
            archived_path = unquote(url.path[len(prefix):])
            contents = filer_fixtures.git('--git-dir', str(self.fixture.remote), 'show',
                                        'baker-street/pr-7:' + archived_path)
            self.assertEqual(contents, path.read_text())

    @unittest.skipUnless(hasattr(os, "mkfifo"), "A named-pipe capability is required")
    def test_an_explicitly_excluded_fifo_is_not_admitted_or_opened(self):
        os.mkfifo(self.fixture.evidence / "ignored.pipe")
        files, skipped, redactions = file_report.collect(
            self.fixture.report, self.fixture.evidence, "moriarty", 1, None,
            "/Users/someone", ["*.pipe", "copy"], 1024)
        self.assertNotIn("round-1/evidence/moriarty/ignored.pipe", files)
        self.assertIn("round-1/evidence/moriarty/probes/attack.ts", files)
        self.assertEqual(skipped, [])

    def test_omitted_large_files_have_an_archived_record(self):
        (self.fixture.evidence / "oversized.log").write_text("x" * 32)
        result = self.fixture.run_filer("--max-file-bytes", "16")
        self.assertEqual(result.returncode, 0, result.stderr)
        name = "round-1/moriarty.omissions.json"
        self.assertIn(name, self.fixture.branch_files())
        document = json.loads(filer_fixtures.git("--git-dir", str(self.fixture.remote), "show", "baker-street/pr-7:" + name))
        self.assertEqual(document, {"max_file_bytes": 16, "omitted": ["oversized.log"]})

    def test_retry_after_a_lost_acknowledgement_preserves_one_history_entry(self):
        self.fixture.gh.write_text(filer_fixtures.FAKE_GH +
            "\nif method in ('POST', 'PATCH') and os.environ.get('LOSE_ACK'):\n"
            "    sys.exit('acknowledgement lost after saving')\n")
        for role in ("moriarty", "report"):
            with self.subTest(role=role):
                self.fixture.env["LOSE_ACK"] = "1"
                lost = self.fixture.run_filer("--role", role)
                self.assertEqual(lost.returncode, 2, lost.stdout + lost.stderr)
                before = self.fixture.comments()
                del self.fixture.env["LOSE_ACK"]
                retry = self.fixture.run_filer("--role", role)
                self.assertEqual(retry.returncode, 0, retry.stderr)
                self.assertEqual(self.fixture.comments(), before)
