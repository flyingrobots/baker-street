"""scripts/file_report.py: archive a report on the evidence branch and update its role's comment."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts' / 'file_report.py'
sys.path.insert(0, str(ROOT / 'scripts'))
import file_report  # noqa: E402

HEAD = 'a' * 40
FAKE_GH = textwrap.dedent('''\
    #!/usr/bin/env python3
    """A stand-in for `gh api`, keeping issue comments in a JSON file."""
    import json, os, sys
    store = os.environ['FAKE_GH_STORE']
    data = json.load(open(store)) if os.path.exists(store) else {'next': 1, 'comments': []}
    args = sys.argv[1:]
    assert args[0] == 'api', args
    method, path, inp = 'GET', None, None
    i = 1
    while i < len(args):
        a = args[i]
        if a == '-X': method = args[i + 1]; i += 2; continue
        if a == '--input': inp = json.load(open(args[i + 1])); i += 2; continue
        if a in ('--paginate',): i += 1; continue
        path = a; i += 1
    if os.environ.get('FAKE_GH_FAIL'):
        sys.exit(os.environ['FAKE_GH_FAIL'])
    login = os.environ.get('FAKE_GH_LOGIN', 'filer')
    if method == 'GET' and path == 'user':
        print(json.dumps({'login': login}))
    elif method == 'GET' and ('/git/ref/heads/' in path or '/compare/' in path):
        snapshot = json.loads(os.environ['FAKE_GH_REPAIR'])
        print(json.dumps(snapshot['comparison'] if '/compare/' in path else snapshot['ref']))
    elif '/pulls/' in path and '/reviews' in path:
        reviews = data.setdefault('reviews', [])
        if method == 'GET' and '/comments?' in path:
            rid = int(path.split('/reviews/', 1)[1].split('/', 1)[0])
            prior = next(review for review in reviews if review['id'] == rid)
            print(json.dumps([{**comment, 'original_commit_id': prior['commit_id'],
                               'line': 99 if os.environ.get('FAKE_GH_WRONG_INLINE') else comment['line']}
                              for comment in prior['comments']]))
        elif method == 'GET':
            print(json.dumps(reviews))
        elif method == 'POST':
            if os.environ.get('FAKE_GH_REJECT_REVIEW'):
                sys.exit('the review was refused before submission')
            states = {'REQUEST_CHANGES': 'CHANGES_REQUESTED', 'APPROVE': 'APPROVED', 'COMMENT': 'COMMENTED'}
            c = {**inp, 'id': len(reviews)+1, 'user': {'login': login}, 'state': states[inp['event']],
                 'html_url': 'https://example.test/reviews/%d' % (len(reviews)+1)}
            reviews.append(c)
            if os.environ.get('FAKE_GH_LOSE_REVIEW_ACK'):
                json.dump(data, open(store, 'w'))
                sys.exit('the review response was lost')
            print(json.dumps(c))
        else:
            sys.exit('unexpected review method')
    elif method == 'GET' and '/files?' in path:
        print(json.dumps([{'filename': 'app.txt', 'patch': '@@ -1 +1 @@\\n-old\\n+new'}]))
    elif method == 'GET' and '/pulls/' in path:
        snapshot = json.loads(os.environ['FAKE_GH_PULL'])
        if os.environ.get('FAKE_GH_CHANGE_BODY_AFTER_ARCHIVE') and '/commits?' not in path:
            import subprocess
            ref = subprocess.run(['git', '--git-dir', os.environ['FAKE_GH_CHANGE_BODY_AFTER_ARCHIVE'],
                                  'rev-parse', '--verify', 'refs/heads/baker-street/pr-7'], capture_output=True)
            if ref.returncode == 0:
                snapshot['pull']['body'] = 'Changed after the evidence push.'
        print(json.dumps(snapshot['commits'] if '/commits?' in path else snapshot['pull']))
    elif method == 'GET' and '/issues/comments/' in path:
        cid = int(path.rsplit('/', 1)[1])
        print(json.dumps(next(c for c in data['comments'] if c['id'] == cid)))
    elif method == 'GET' and path.endswith('/comments'):
        print(json.dumps(data['comments']))
        hook = os.environ.get('FAKE_GH_AFTER_LIST')
        if hook and not os.path.exists(hook + '.done'):
            open(hook + '.done', 'w').close()
            json.dump(data, open(store, 'w'))
            import subprocess
            subprocess.run([sys.executable, hook, store], check=True)
            sys.exit(0)
    elif method == 'POST':
        c = {'id': data['next'], 'body': inp['body'], 'user': {'login': login},
             'html_url': 'https://example.test/c/%d' % data['next']}
        data['next'] += 1; data['comments'].append(c); print(json.dumps(c))
    elif method == 'PATCH':
        cid = int(path.rsplit('/', 1)[1])
        c = next(c for c in data['comments'] if c['id'] == cid)
        if c['user']['login'] != login:
            sys.exit('HTTP 403: may not edit a comment by %s' % c['user']['login'])
        c['body'] = inp['body']; print(json.dumps(c))
    else:
        sys.exit('unexpected call: %r' % args)
    json.dump(data, open(store, 'w'))
''')


def git(*args, cwd=None):
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


class FilerUnitTests(unittest.TestCase):
    def test_redacts_home_and_temp_paths(self):
        text = '/Users/someone/git/x and /private/tmp/claude-501/abc/f and /var/folders/q1/T/p'
        out = file_report.redact(text, home='/Users/someone')
        self.assertEqual(out, '~/git/x and $TMPDIR/… and $TMPDIR/…')

    def test_scan_names_credentials_and_unredacted_homes(self):
        self.assertTrue(file_report.scan('token ghp_' + 'A' * 36))
        self.assertTrue(file_report.scan('-----BEGIN OPENSSH PRIVATE KEY-----'))
        self.assertTrue(file_report.scan('see /Users/someone/secret'))
        self.assertTrue(file_report.scan('see /home/someone/secret'))
        self.assertEqual(file_report.scan('design tokens.css and ~/git/x'), [])

    def test_a_bare_home_directory_is_redacted_and_detected(self):
        self.assertEqual(file_report.redact('cd /Users/someone; ls /Users/someone.', home='/Users/someone'),
                         'cd ~; ls ~.')
        self.assertEqual(file_report.redact('/Users/someonelse/x', home='/Users/someone'), '/Users/someonelse/x')
        self.assertTrue(file_report.scan('HOME=/home/alice'))
        self.assertTrue(file_report.scan('in /Users/alice'))

    def test_scan_names_the_further_credential_and_path_shapes(self):
        for text in ('-----BEGIN PGP PRIVATE KEY BLOCK-----',
                     'glpat-' + 'a' * 20,
                     'npm_' + 'A' * 36,
                     'AIza' + 'B' * 35,
                     'cd /root/secrets',
                     '{"path": "\\/Users\\/alice\\/x"}',
                     'C:\\Users\\alice\\notes.txt',
                     '~/.claude/projects/-Users-alice-git-x/log',
                     'see /users/alice/notes',
                     'see /USERS/alice/notes',
                     'url %2FUsers%2Falice%2Fnotes',
                     'file:///Users/alice/notes'):
            with self.subTest(text=text):
                self.assertTrue(file_report.scan(text))
        self.assertEqual(file_report.scan('the /rooted tree and npm_test and glpat- docs'), [])

    def test_temp_redaction_leaves_urls_and_home_relative_paths_alone(self):
        text = 'see https://example.test/tmp/page and ~/tmp/notes; ran in /private/tmp/run-1/x'
        self.assertEqual(file_report.redact(text, home='/Users/someone'),
                         'see https://example.test/tmp/page and ~/tmp/notes; ran in $TMPDIR/…')

    def test_archive_paths(self):
        self.assertEqual(file_report.archive_path(3, 'moriarty'), 'round-3/moriarty.md')
        self.assertEqual(file_report.archive_path(1, 'watson', 'first'), 'round-1/watson-first.md')

    def test_the_comment_limit_is_kept_in_bytes_as_well_as_characters(self):
        report = 'é' * 40000   # 40,000 characters, 80,000 UTF-8 bytes
        body = file_report.render_comment(role='moriarty', repo='o/r', pr=7, tldr='T.', report=report,
                                          report_url='u', earlier=[], rows=[], row=('t', 'h', 'w', 'a', 'y'))
        self.assertLess(len(body.encode('utf-8')), file_report.COMMENT_LIMIT)
        self.assertIn('[the full report](u)', body)

    def test_changelog_rows_survive_an_edit_and_one_is_appended(self):
        body = file_report.render_comment(
            role='holmes', repo='o/r', pr=7, tldr='First.', report='Report one.', report_url='u1',
            earlier=[], rows=[], row=('2026-01-01 00:00 UTC', 'aaaaaaa', 'Round 1 filed', 'agent', 'review'))
        rows = file_report.parse_changelog(body)
        self.assertEqual(len(rows), 1)
        body2 = file_report.render_comment(
            role='holmes', repo='o/r', pr=7, tldr='Second.', report='Report two.', report_url='u2',
            earlier=[('Round 1', 'u1')], rows=rows, row=('2026-01-02 00:00 UTC', 'bbbbbbb', 'Round 2 filed', 'agent', 'review'))
        self.assertEqual(len(file_report.parse_changelog(body2)), 2)
        self.assertTrue(body2.startswith(file_report.marker('holmes', 7)))
        self.assertIn('**TL;DR.** Second.', body2)
        self.assertIn('[Round 1](u1)', body2)
        self.assertLess(body2.index('**TL;DR.**'), body2.index('Report two.'))
        self.assertLess(body2.index('Report two.'), body2.index('## Changelog'))

    def test_a_changelog_inside_the_report_is_not_taken_for_the_comments_own(self):
        report = 'Findings.\n\n## Changelog\n\n| Date | Note | A | B | C |\n| --- | --- | --- | --- | --- |\n| x | y | z | w | v |\n'
        row = ('2026-01-01 00:00 UTC', 'aaaaaaa', 'Round 1 filed', 'agent', 'review')
        body = file_report.render_comment(role='holmes', repo='o/r', pr=7, tldr='T.', report=report,
                                          report_url='u', earlier=[], rows=[], row=row)
        self.assertEqual(file_report.parse_changelog(body), [row])

    def test_a_report_too_long_for_a_comment_is_linked_not_inlined(self):
        body = file_report.render_comment(
            role='moriarty', repo='o/r', pr=7, tldr='Long.', report='x' * 70000, report_url='u',
            earlier=[], rows=[], row=('t', 'h', 'w', 'a', 'y'))
        self.assertLess(len(body), file_report.COMMENT_LIMIT)
        self.assertIn('[the full report](u)', body)


class FilerEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.remote = t / 'remote.git'
        git('init', '-q', '--bare', str(self.remote))
        seed = t / 'seed'
        git('init', '-q', str(seed))
        (seed / 'app.txt').write_text('main code\n')
        git('-C', str(seed), 'add', '.')
        git('-C', str(seed), '-c', 'user.name=T', '-c', 'user.email=t@example.test', 'commit', '-q', '-m', 'main')
        git('-C', str(seed), 'push', '-q', str(self.remote), 'HEAD:refs/heads/main')
        self.gh = t / 'gh'
        self.gh.write_text(FAKE_GH)
        self.gh.chmod(0o755)
        self.store = t / 'store.json'
        self.report = t / 'MORIARTY.md'
        self.report.write_text('# Moriarty\n\nProbe ran from /Users/someone/x.\n')
        self.evidence = t / 'evidence'
        (self.evidence / 'probes').mkdir(parents=True)
        (self.evidence / 'probes' / 'attack.ts').write_text('console.log(1)\n')
        (self.evidence / 'copy').mkdir()
        (self.evidence / 'copy' / 'src.ts').write_text('a copy of the source tree\n')
        self.env = {**os.environ, 'BAKER_STREET_GH': str(self.gh), 'FAKE_GH_STORE': str(self.store), 'HOME': '/Users/someone',
                    'GIT_AUTHOR_NAME': 'T', 'GIT_AUTHOR_EMAIL': 't@example.test',
                    'GIT_COMMITTER_NAME': 'T', 'GIT_COMMITTER_EMAIL': 't@example.test'}

    def tearDown(self):
        self.tmp.cleanup()

    def run_filer(self, *extra, round_=1, report=None):
        args = [sys.executable, str(SCRIPT), '--repo', 'o/r', '--pr', '7', '--remote', str(self.remote),
                '--role', 'moriarty', '--round', str(round_), '--head', HEAD, '--report', str(report or self.report),
                '--evidence', str(self.evidence), '--tldr', 'Round %d.' % round_, '--who', 'agent', '--why', 'review',
                '--trailer', 'Agent-Tool: test', *extra]
        return subprocess.run(args, env=self.env, capture_output=True, text=True)

    def branch_files(self):
        return git('--git-dir', str(self.remote), 'ls-tree', '-r', '--name-only', 'baker-street/pr-7').split()

    def comments(self):
        return json.loads(self.store.read_text())['comments'] if self.store.exists() else []

    def case_post(self, verdict='CHANGES_REQUIRED', head=HEAD, update=None, opening='Watson took up the papers.'):
        self.env['FAKE_GH_PULL'] = json.dumps({
            'pull': {'head': {'sha': head}, 'user': {'login': 'Contributor'},
                     'title': 'Correct the notice', 'commits': 1, 'state': 'open',
                     'base': {'sha': 'e' * 40}, 'body': 'The original description.'},
            'commits': [{'sha': head, 'commit': {'message': 'Correct the notice',
                                               'committer': {'date': '2025-01-01T01:00:00Z'}}}],
        })
        record = self.report.with_name('case-post.json')
        record.write_text(json.dumps({
            'title': 'The Case of the Notice',
            'opening': opening,
            'update': update,
            'verdict': verdict,
            'closing': 'Holmes put the papers in order.',
        }))
        return ('--role', 'report', '--head', head, '--case-post', str(record))

    def test_case_preview_discloses_timeline_and_keeps_remote_untouched(self):
        result = self.run_filer(*self.case_post(), '--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Thank you, @Contributor,', result.stdout)
        self.assertIn('<summary>Commit and review timeline</summary>', result.stdout)
        self.assertIn('section Author commits', result.stdout)
        self.assertIn('section Baker Street review', result.stdout)
        self.assertIn('Review 1 — CHANGES_REQUIRED', result.stdout)
        self.assertEqual(self.comments(), [])
        self.assertEqual(git('--git-dir', str(self.remote), 'branch', '--list', 'baker-street/pr-7').strip(), '')

    def test_case_revision_keeps_opening_history_and_acknowledges_acceptance(self):
        initial = self.run_filer(*self.case_post())
        self.assertEqual(initial.returncode, 0, initial.stderr)
        [first] = self.comments()
        self.report.write_text('The particulars of the amended papers.')
        revised = self.case_post('READY', 'b'*40, 'The visitor returned.', opening='Rewritten opening.')
        second = self.run_filer(*revised, round_=2)
        self.assertEqual(second.returncode, 0, second.stderr)
        [current] = self.comments()
        self.assertEqual(current['id'], first['id'])
        self.assertIn('> Watson took up the papers.', current['body'])
        self.assertNotIn('Rewritten opening.', current['body'])
        self.assertEqual(file_report.parse_changelog(current['body'])[0],
                         file_report.parse_changelog(first['body'])[0])
        self.assertIn('> The visitor returned.', current['body'])
        self.assertIn('Review 1 — CHANGES_REQUIRED', current['body'])
        self.assertIn('Review 2 — READY', current['body'])
        self.assertIn('The particulars of the amended papers.', current['body'])
        self.assertNotIn('# Moriarty', current['body'])
        self.assertIn('This review accepts the examined change.', current['body'])
        self.assertEqual(len(file_report.parse_changelog(current['body'])), 2)

    def formal_review(self, line=1, verdict='CHANGES_REQUIRED'):
        args = self.case_post(verdict)
        review = self.report.with_name('formal.json')
        basis = {'base': 'e' * 40, 'title': 'Correct the notice',
                 'body_sha256': hashlib.sha256(b'The original description.').hexdigest()}
        review.write_text(json.dumps({'basis': basis, 'summary': 'Please amend the notice.',
                                      'comments': [{'path': 'app.txt', 'line': line, 'body': 'Correct the notice.'}]}))
        return (*args, '--formal-review', str(review))

    def test_formal_review_and_inline_findings_file_once(self):
        args = self.formal_review()
        preview = self.run_filer(*args, '--dry-run')
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn('REQUEST_CHANGES', preview.stdout)
        self.assertEqual(self.comments(), [])
        self.assertEqual(git('--git-dir', str(self.remote), 'branch', '--list', 'baker-street/pr-7').strip(), '')
        for _ in range(2):
            result = self.run_filer(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
        [review] = json.loads(self.store.read_text())['reviews']
        [case] = self.comments()
        self.assertEqual((review['state'], review['commit_id']), ('CHANGES_REQUESTED', HEAD))
        self.assertEqual(review['comments'], [{'path': 'app.txt', 'line': 1, 'side': 'RIGHT', 'body': 'Correct the notice.'}])
        self.assertIn(case['html_url'], review['body'])

    def test_formal_review_recovers_a_submitted_approval_after_a_lost_acknowledgement(self):
        self.env['FAKE_GH_LOSE_REVIEW_ACK'] = '1'
        result = self.run_filer(*self.formal_review(verdict='READY'))
        self.assertEqual(result.returncode, 0, result.stderr)
        [review] = json.loads(self.store.read_text())['reviews']
        self.assertEqual(review['state'], 'APPROVED')
        self.assertIn(review['html_url'], result.stdout)

    def test_formal_review_refuses_a_changed_description_at_the_same_head(self):
        args = self.formal_review()
        snapshot = json.loads(self.env['FAKE_GH_PULL'])
        snapshot['pull']['body'] = 'A different description at the same head.'
        self.env['FAKE_GH_PULL'] = json.dumps(snapshot)
        self.assert_refused_before_writing(self.run_filer(*args), 'description')

    def test_a_description_edit_during_archival_prevents_case_and_review_publication(self):
        args = self.formal_review()
        self.env['FAKE_GH_CHANGE_BODY_AFTER_ARCHIVE'] = str(self.remote)
        result = self.run_filer(*args)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('description', result.stderr)
        self.assertEqual(self.comments(), [])

    def test_formal_review_checks_the_line_of_the_published_finding(self):
        self.env['FAKE_GH_WRONG_INLINE'] = '1'
        result = self.run_filer(*self.formal_review())
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('confirm all inline findings', result.stderr)

    def test_public_case_preserves_two_legacy_filings_in_one_round(self):
        for label in ('first', 'amended'):
            self.assertEqual(self.run_filer('--role', 'report', '--label', label).returncode, 0)
        arguments = self.formal_review()
        prose_path = Path(arguments[arguments.index('--case-post')+1])
        prose = json.loads(prose_path.read_text())
        prose['update'] = 'The author returned with the folio.'
        prose_path.write_text(json.dumps(prose))
        result = self.run_filer(*arguments, round_=2)
        self.assertEqual(result.returncode, 0, result.stderr)
        [comment] = self.comments()
        self.assertEqual(len(file_report.parse_changelog(comment['body'])), 3)

    def test_a_superseded_filing_cannot_submit_its_missing_approval(self):
        original = tuple(self.formal_review(verdict='READY'))
        prose_path = Path(original[original.index('--case-post')+1])
        review_path = Path(original[-1])
        original_prose = prose_path.with_name('round-one-prose.json')
        original_review = review_path.with_name('round-one-formal.json')
        original_prose.write_bytes(prose_path.read_bytes())
        original_review.write_bytes(review_path.read_bytes())
        original = tuple(str(original_prose) if word == str(prose_path)
                         else str(original_review) if word == str(review_path) else word for word in original)
        self.env['FAKE_GH_REJECT_REVIEW'] = '1'
        self.assertEqual(self.run_filer(*original).returncode, 2)
        self.env.pop('FAKE_GH_REJECT_REVIEW')
        updated = self.formal_review()
        prose = json.loads(prose_path.read_text())
        prose['update'] = 'The visitor brought a further paper.'
        prose_path.write_text(json.dumps(prose))
        self.assertEqual(self.run_filer(*updated, round_=2).returncode, 0)
        result = self.run_filer(*original)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('superseded', result.stderr)
        [latest] = json.loads(self.store.read_text())['reviews']
        self.assertEqual(latest['state'], 'CHANGES_REQUESTED')

    def test_same_round_hand_edit_cannot_change_the_case_under_a_retried_approval(self):
        args = self.formal_review(verdict='READY')
        self.env['FAKE_GH_REJECT_REVIEW'] = '1'
        self.assertEqual(self.run_filer(*args).returncode, 2)
        self.env.pop('FAKE_GH_REJECT_REVIEW')
        state = json.loads(self.store.read_text())
        [comment] = state['comments']
        original = comment['body']
        comment['body'] = original.replace('Review 1 — READY.', 'Review 1 — CHANGES_REQUIRED.')
        self.assertNotEqual(comment['body'], original, 'The fake receipt must contain the changed verdict')
        self.store.write_text(json.dumps(state))
        result = self.run_filer(*args)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('verdict or head', result.stderr)
        self.assertEqual(json.loads(self.store.read_text()).get('reviews', []), [])

    def test_dry_run_refuses_a_conflicting_formal_review_receipt(self):
        args = self.formal_review()
        self.assertEqual(self.run_filer(*args).returncode, 0)
        review_path = Path(args[-1])
        record = json.loads(review_path.read_text())
        record['summary'] = 'A different account of the same examination.'
        review_path.write_text(json.dumps(record))
        result = self.run_filer(*args, '--dry-run')
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('different or dismissed review', result.stderr)
        self.assertEqual(len(json.loads(self.store.read_text())['reviews']), 1)

    def test_formal_review_refuses_an_unanchored_finding_before_writing(self):
        self.assert_refused_before_writing(self.run_filer(*self.formal_review(line=2)), 'changed line')

    def test_investigator_paper_can_be_archived_without_a_comment(self):
        result = self.run_filer('--archive-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('round-1/moriarty.md', self.branch_files())
        self.assertEqual(self.comments(), [])

    def offer_repair(self, expected_tip='b' * 40):
        args = self.case_post()
        tip = 'b' * 40
        record_path = Path(args[-1])
        prose = json.loads(record_path.read_text())
        prose['repair'] = {'branch': 'baker-street/repair-7', 'head': tip, 'checks': 'Targeted tests passed.'}
        record_path.write_text(json.dumps(prose))
        self.env['FAKE_GH_REPAIR'] = json.dumps({
            'ref': {'object': {'type': 'commit', 'sha': expected_tip}},
            'comparison': {
                'status': 'ahead', 'merge_base_commit': {'sha': HEAD}, 'ahead_by': 1,
                'commits': [{'sha': tip, 'parents': [{'sha': HEAD}]}],
            },
        })
        return args

    def test_case_preview_offers_published_repair_and_independent_reproduction(self):
        result = self.run_filer(*self.offer_repair(), '--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('git cherry-pick ' + 'b' * 40, result.stdout)
        self.assertIn('Targeted tests passed.', result.stdout)
        self.assertIn('Reproduce and repair independently', result.stdout)
        self.assertEqual(self.comments(), [])

    def test_case_refuses_to_offer_a_repair_whose_branch_moved(self):
        self.assert_refused_before_writing(self.run_filer(*self.offer_repair(expected_tip='c' * 40)),
                                           'repair branch')

    def test_case_post_refuses_a_stale_pull_head(self):
        args = self.case_post(head='b'*40)
        self.assert_refused_before_writing(self.run_filer(*args, '--head', HEAD), 'pull request head')

    def test_first_report_creates_the_orphan_branch_and_the_comment(self):
        r = self.run_filer()
        self.assertEqual(r.returncode, 0, r.stderr)
        files = self.branch_files()
        self.assertIn('round-1/moriarty.md', files)
        self.assertIn('round-1/evidence/moriarty/probes/attack.ts', files)
        self.assertIn('README.md', files)
        self.assertNotIn('app.txt', files)  # an orphan: nothing from main
        self.assertFalse(any('/copy/' in f for f in files))  # source-tree copies are left out
        archived = git('--git-dir', str(self.remote), 'show', 'baker-street/pr-7:round-1/moriarty.md')
        self.assertIn('~/x', archived)
        self.assertNotIn('/Users/someone', archived)
        log = git('--git-dir', str(self.remote), 'log', '-1', '--format=%B', 'baker-street/pr-7')
        self.assertIn('o/r#7', log)
        self.assertIn('Redacted:\n- round-1/moriarty.md: 1 machine path', log)
        self.assertIn('Agent-Tool: test', log)
        [c] = self.comments()
        self.assertTrue(c['body'].startswith(file_report.marker('moriarty', 7)))
        self.assertIn('**TL;DR.** Round 1.', c['body'])

    def test_second_report_adds_to_the_branch_and_edits_the_same_comment(self):
        self.assertEqual(self.run_filer().returncode, 0)
        r = self.run_filer(round_=2)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('round-1/moriarty.md', self.branch_files())
        self.assertIn('round-2/moriarty.md', self.branch_files())
        [c] = self.comments()
        self.assertIn('**TL;DR.** Round 2.', c['body'])
        self.assertIn('round-1/moriarty.md', c['body'])  # a link to the earlier report
        self.assertEqual(len(file_report.parse_changelog(c['body'])), 2)
        count = git('--git-dir', str(self.remote), 'rev-list', '--count', 'baker-street/pr-7').strip()
        self.assertEqual(count, '2')  # added to, never rewritten

    def test_a_secret_stops_the_filer_before_any_push_or_comment(self):
        self.report.write_text('leaked ghp_' + 'B' * 36 + '\n')
        r = self.run_filer()
        self.assertEqual(r.returncode, 2)
        self.assertIn('credential', r.stderr)
        self.assertEqual(git('--git-dir', str(self.remote), 'branch', '--list', 'baker-street/pr-7').strip(), '')
        self.assertEqual(self.comments(), [])

    def test_a_private_path_in_undecodable_evidence_stops_the_filer(self):
        (self.evidence / 'probes' / 'dump.bin').write_bytes(b'\xff /Users/another-person/private/workspace.txt')
        r = self.run_filer()
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn('not UTF-8', r.stderr)
        self.assertEqual(git('--git-dir', str(self.remote), 'branch', '--list', 'baker-street/pr-7').strip(), '')
        self.assertEqual(self.comments(), [])

    def test_any_evidence_that_is_not_utf8_text_stops_the_filer(self):
        import gzip
        token = 'ghp_' + 'E' * 36
        for name, data in (('plain.bin', b'\xff\x00binary'),
                           ('utf16.txt', ('token ' + token).encode('utf-16')),
                           ('utf16le.txt', ('token ' + token).encode('utf-16-le')),
                           ('log.gz', gzip.compress(('token ' + token).encode()))):
            with self.subTest(name=name):
                path = self.evidence / 'probes' / name
                path.write_bytes(data)
                try:
                    self.assert_refused_before_writing(self.run_filer(), 'not UTF-8')
                finally:
                    path.unlink()

    def test_a_report_that_is_not_utf8_stops_the_filer_before_any_push(self):
        self.report.write_bytes(b'# Moriarty\n\xff\n')
        r = self.run_filer()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn('UTF-8', r.stderr)
        self.assertEqual(git('--git-dir', str(self.remote), 'branch', '--list', 'baker-street/pr-7').strip(), '')
        self.assertEqual(self.comments(), [])

    def assert_refused_before_writing(self, r, phrase):
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn(phrase, r.stderr)
        self.assertEqual(git('--git-dir', str(self.remote), 'branch', '--list', 'baker-street/pr-7').strip(), '')
        self.assertEqual(self.comments(), [])

    def test_missing_evidence_directory_stops_the_filer(self):
        self.evidence = self.evidence / 'absent'
        self.assert_refused_before_writing(self.run_filer(), 'evidence')

    def test_evidence_that_is_a_file_stops_the_filer(self):
        self.evidence = self.evidence / 'probes' / 'attack.ts'
        self.assert_refused_before_writing(self.run_filer(), 'evidence')

    @unittest.skipIf(hasattr(os, 'geteuid') and os.geteuid() == 0, 'root reads every directory')
    def test_an_unreadable_evidence_subdirectory_stops_the_filer(self):
        locked = self.evidence / 'locked'
        (locked / 'inner').mkdir(parents=True)
        (locked / 'inner' / 'out.txt').write_text('hidden\n')
        locked.chmod(0o000)
        try:
            r = self.run_filer()
        finally:
            locked.chmod(0o755)
        self.assert_refused_before_writing(r, 'evidence')

    def test_a_credential_in_any_published_field_stops_the_filer(self):
        token = 'ghp_' + 'C' * 36
        for flag in ('--tldr', '--who', '--why', '--trailer'):
            with self.subTest(flag=flag):
                self.assert_refused_before_writing(self.run_filer(flag, 'leaked ' + token), 'credential')

    def test_a_credential_in_an_evidence_filename_stops_the_filer(self):
        token = 'ghp_' + 'D' * 36
        (self.evidence / (token + '.txt')).write_text('clean\n')
        r = self.run_filer()
        self.assert_refused_before_writing(r, 'credential')
        self.assertNotIn(token, r.stderr)
        self.assertNotIn(token[:8], r.stderr)

    def test_the_home_directory_in_a_published_field_is_redacted(self):
        r = self.run_filer('--tldr', 'Ran from /Users/someone/git/x.')
        self.assertEqual(r.returncode, 0, r.stderr)
        [c] = self.comments()
        self.assertIn('**TL;DR.** Ran from ~/git/x.', c['body'])

    def test_two_labelled_reports_in_one_round_keep_their_own_evidence(self):
        result = self.evidence / 'probes' / 'result.txt'
        result.write_text('first findings\n')
        self.assertEqual(self.run_filer('--label', 'first').returncode, 0)
        result.write_text('repaired findings\n')
        self.assertEqual(self.run_filer('--label', 'repairs').returncode, 0)

        def show(path):
            return git('--git-dir', str(self.remote), 'show', 'baker-street/pr-7:' + path)
        self.assertEqual(show('round-1/evidence/moriarty-first/probes/result.txt'), 'first findings\n')
        self.assertEqual(show('round-1/evidence/moriarty-repairs/probes/result.txt'), 'repaired findings\n')

    def test_a_label_with_a_space_is_listed_whole(self):
        self.assertEqual(self.run_filer('--label', 'first pass').returncode, 0)
        r = self.run_filer(round_=2)
        self.assertEqual(r.returncode, 0, r.stderr)
        [c] = self.comments()
        self.assertIn('round-1/moriarty-first%20pass.md)', c['body'])
        index = git('--git-dir', str(self.remote), 'show', 'baker-street/pr-7:README.md')
        self.assertIn('[moriarty-first pass](round-1/moriarty-first%20pass.md)', index)

    def test_the_report_comment_keeps_every_rounds_section_as_written(self):
        first = Path(self.tmp.name) / 'REPORT-1.md'
        first.write_text('FIRST DECISION: NOT READY.\n')
        second = Path(self.tmp.name) / 'REPORT-2.md'
        second.write_text('SECOND DECISION: READY.\n')
        self.assertEqual(self.run_filer('--role', 'report', '--tldr', 'Round 1: CHANGES_REQUIRED.', report=first).returncode, 0)
        [c] = self.comments()
        body = c['body']
        section = body[body.index('#### Round 1'):body.index(file_report.SECTIONS_END)].rstrip('\n')
        self.assertIn('Round 1: CHANGES_REQUIRED.', section)
        r = self.run_filer('--role', 'report', '--tldr', 'Round 2: READY.', round_=2, report=second)
        self.assertEqual(r.returncode, 0, r.stderr)
        [c] = self.comments()
        body = c['body']
        self.assertIn(section, body)
        self.assertLess(body.index('#### Round 1'), body.index('#### Round 2'))
        self.assertTrue(body.split('**TL;DR.** ', 1)[1].startswith('Round 2: READY.'))
        self.assertIn('SECOND DECISION: READY.', body)   # the latest report, inline
        self.assertNotIn('FIRST DECISION', body)          # earlier reports are linked, not inlined
        self.assertIn('round-1/report.md', body)
        self.assertEqual(len(file_report.parse_changelog(body)), 2)

    def plant_report_comment(self, sections):
        body = '\n'.join([file_report.marker('report', 7), '## Baker Street: report', '', '**TL;DR.** Old.', '',
                          file_report.SECTIONS_START, sections, file_report.SECTIONS_END, '', file_report.CHANGELOG_MARK,
                          '## Changelog', '', file_report.CHANGELOG_HEADER, '| --- | --- | --- | --- | --- |',
                          '| 2026-01-01 00:00 UTC | aaaaaaa | Round 1 report report filed | agent | review |'])
        self.plant('filer', body)

    def test_a_report_comment_with_no_room_left_is_refused_before_any_push(self):
        self.plant_report_comment('#### Round 1\n\n' + 'x' * 66000)
        r = self.run_filer('--role', 'report', round_=2)
        self.assert_refused_before_writing_branch(r, 'limit')

    def test_a_report_comment_that_lost_its_section_markers_is_refused_before_any_push(self):
        self.plant_report_comment('#### Round 1\n\nkept.')
        data = json.loads(self.store.read_text())
        data['comments'][0]['body'] = data['comments'][0]['body'].replace(file_report.SECTIONS_START, '')
        self.store.write_text(json.dumps(data))
        r = self.run_filer('--role', 'report', round_=2)
        self.assert_refused_before_writing_branch(r, 'section markers')

    def assert_refused_before_writing_branch(self, r, phrase):
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn(phrase, r.stderr)
        self.assertEqual(git('--git-dir', str(self.remote), 'branch', '--list', 'baker-street/pr-7').strip(), '')

    def test_quoted_markers_in_a_tldr_or_report_cannot_disturb_the_kept_sections(self):
        quoting = Path(self.tmp.name) / 'QUOTING.md'
        quoting.write_text('The comment uses %s and %s and %s.\n'
                           % (file_report.SECTIONS_START, file_report.SECTIONS_END, file_report.marker('report', 7)))
        tldr = 'Round 1 quotes %s here.' % file_report.SECTIONS_END
        self.assertEqual(self.run_filer('--role', 'report', '--tldr', tldr, report=quoting).returncode, 0)
        [c] = self.comments()
        kept = file_report.earlier_sections(c['body'])
        self.assertEqual(kept.count('#### Round'), 1)
        r = self.run_filer('--role', 'report', '--tldr', 'Round 2.', round_=2, report=quoting)
        self.assertEqual(r.returncode, 0, r.stderr)
        [c] = self.comments()
        after = file_report.earlier_sections(c['body'])
        self.assertTrue(after.startswith(kept))
        self.assertEqual(after.count('#### Round'), 2)
        self.assertEqual(c['body'].count(file_report.SECTIONS_START), 1)
        self.assertEqual(c['body'].count(file_report.SECTIONS_END), 1)

    def test_a_report_quoting_another_roles_marker_does_not_capture_that_comment(self):
        self.report.write_text('# Holmes\n\nThe report comment begins %s.\n' % file_report.marker('report', 7))
        self.assertEqual(self.run_filer('--role', 'holmes', '--tldr', 'Holmes.').returncode, 0)
        case = Path(self.tmp.name) / 'CASE.md'
        case.write_text('Case summary; Holmes\'s comment begins %s.\n' % file_report.marker('holmes', 7))
        r = self.run_filer('--role', 'report', '--tldr', 'Decision.', report=case)
        self.assertEqual(r.returncode, 0, r.stderr)
        holmes, report = self.comments()
        self.assertTrue(holmes['body'].startswith(file_report.marker('holmes', 7)))
        self.assertIn('**TL;DR.** Holmes.', holmes['body'])
        self.assertTrue(report['body'].startswith(file_report.marker('report', 7)))
        self.assertIn('**TL;DR.** Decision.', report['body'])

    def test_a_section_added_by_an_overlapping_filing_is_kept(self):
        self.assertEqual(self.run_filer('--role', 'report', '--tldr', 'Round 1.').returncode, 0)
        hook = Path(self.tmp.name) / 'overlap.py'
        hook.write_text(textwrap.dedent('''\
            import json, sys
            store = sys.argv[1]
            data = json.load(open(store))
            c = data['comments'][0]
            end = %r
            c['body'] = c['body'].replace(end, '\\n#### Round 1 (other), filed by a second filer\\n' + end, 1)
            json.dump(data, open(store, 'w'))
        ''') % file_report.SECTIONS_END)
        self.env['FAKE_GH_AFTER_LIST'] = str(hook)
        r = self.run_filer('--role', 'report', '--tldr', 'Round 2.', round_=2)
        self.assertEqual(r.returncode, 0, r.stderr)
        [c] = self.comments()
        kept = file_report.earlier_sections(c['body'])
        self.assertIn('filed by a second filer', kept)
        self.assertIn('#### Round 2', kept)

    def test_a_comment_created_by_an_overlapping_first_filing_is_not_doubled(self):
        hook = Path(self.tmp.name) / 'first.py'
        hook.write_text(textwrap.dedent('''\
            import json, sys
            store = sys.argv[1]
            data = json.load(open(store))
            body = '\\n'.join([%r, '## Baker Street: Moriarty', '', '**TL;DR.** Other.', '', %r, '## Changelog', '',
                               %r, '| --- | --- | --- | --- | --- |',
                               '| 2026-01-01 00:00 UTC | bbbbbbb | Round 1 moriarty report filed (other) | agent | review |'])
            data['comments'].append({'id': data['next'], 'body': body, 'user': {'login': 'filer'},
                                     'html_url': 'https://example.test/c/%%d' %% data['next']})
            data['next'] += 1
            json.dump(data, open(store, 'w'))
        ''') % (file_report.marker('moriarty', 7), file_report.CHANGELOG_MARK, file_report.CHANGELOG_HEADER))
        self.env['FAKE_GH_AFTER_LIST'] = str(hook)
        r = self.run_filer()
        self.assertEqual(r.returncode, 0, r.stderr)
        [c] = self.comments()
        self.assertEqual(len(file_report.parse_changelog(c['body'])), 2)

    def test_a_long_report_does_not_fill_the_report_comment(self):
        long_report = Path(self.tmp.name) / 'LONG.md'
        long_report.write_text('# Case\n\n' + 'y' * 60000 + '\n')
        self.assertEqual(self.run_filer('--role', 'report', report=long_report).returncode, 0)
        for round_ in (2, 3):
            r = self.run_filer('--role', 'report', '--tldr', 'Round %d decision.' % round_, round_=round_, report=long_report)
            self.assertEqual(r.returncode, 0, r.stderr)
        [c] = self.comments()
        self.assertLess(len(c['body']), file_report.COMMENT_LIMIT)
        for round_ in (1, 2, 3):
            self.assertIn('#### Round %d' % round_, c['body'])

    def test_the_report_comment_links_the_archived_check_and_case(self):
        for role in ('checker', 'case'):
            r = subprocess.run([sys.executable, str(SCRIPT), '--repo', 'o/r', '--pr', '7', '--remote', str(self.remote),
                                '--role', role, '--round', '1', '--head', HEAD, '--report', str(self.report),
                                '--who', 'agent', '--why', 'review'], env=self.env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.run_filer('--role', 'report').returncode, 0)
        [c] = self.comments()
        self.assertIn('round-1/checker.md', c['body'])
        self.assertIn('round-1/case.md', c['body'])

    def test_an_investigators_comment_still_shows_only_the_latest_report(self):
        self.assertEqual(self.run_filer().returncode, 0)
        self.report.write_text('# Moriarty\n\nRound two findings.\n')
        self.assertEqual(self.run_filer(round_=2).returncode, 0)
        [c] = self.comments()
        self.assertIn('Round two findings.', c['body'])
        self.assertNotIn('Probe ran from', c['body'])

    def test_a_symlink_in_the_evidence_stops_the_filer(self):
        secret = Path(self.tmp.name) / 'confidential.txt'
        secret.write_text('outside the evidence directory\n')
        (self.evidence / 'probes' / 'link.txt').symlink_to(secret)
        self.assert_refused_before_writing(self.run_filer(), 'symlink')

    def test_a_symlinked_evidence_subdirectory_stops_the_filer(self):
        outside = Path(self.tmp.name) / 'outside'
        outside.mkdir()
        (outside / 'private.txt').write_text('outside\n')
        (self.evidence / 'linked').symlink_to(outside, target_is_directory=True)
        self.assert_refused_before_writing(self.run_filer(), 'symlink')

    def plant(self, login, body):
        data = json.loads(self.store.read_text()) if self.store.exists() else {'next': 1, 'comments': []}
        data['comments'].append({'id': data['next'], 'body': body, 'user': {'login': login},
                                 'html_url': 'https://example.test/c/%d' % data['next']})
        data['next'] += 1
        self.store.write_text(json.dumps(data))

    def test_a_marked_comment_by_another_author_stops_the_filer_before_any_push(self):
        forged = '\n'.join([file_report.marker('moriarty', 7), 'FORGED: READY.', file_report.CHANGELOG_MARK,
                            '## Changelog', '', file_report.CHANGELOG_HEADER, '| --- | --- | --- | --- | --- |',
                            '| 2026-01-01 00:00 UTC | fffffff | forged row | intruder | mischief |'])
        self.plant('intruder', forged)
        r = self.run_filer()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn('intruder', r.stderr)
        self.assertIn('delete it or edit out its marker', r.stderr)
        self.assertNotIn('hide', r.stderr)
        self.assertEqual(git('--git-dir', str(self.remote), 'branch', '--list', 'baker-street/pr-7').strip(), '')
        [only] = self.comments()
        self.assertEqual(only['body'], forged)   # neither edited nor joined by a second role comment

    @unittest.skipIf(hasattr(os, 'geteuid') and os.geteuid() == 0, 'root reads every file')
    def test_an_unreadable_evidence_file_is_refused_not_a_traceback(self):
        locked = self.evidence / 'probes' / 'locked.txt'
        locked.write_text('hidden\n')
        locked.chmod(0o000)
        try:
            r = self.run_filer()
        finally:
            locked.chmod(0o644)
        self.assertNotIn('Traceback', r.stderr)
        self.assert_refused_before_writing(r, 'cannot be read')

    def test_exclude_also_leaves_out_matching_files(self):
        (self.evidence / 'probes' / 'baker-street-v9.zip').write_bytes(b'PK\x03\x04\x00')
        r = self.run_filer('--exclude', '*.zip')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(any(f.endswith('.zip') for f in self.branch_files()))
        self.assertIn('round-1/evidence/moriarty/probes/attack.ts', self.branch_files())

    def test_a_second_unlabelled_filing_cannot_replace_the_first(self):
        self.assertEqual(self.run_filer().returncode, 0)
        first = git('--git-dir', str(self.remote), 'show', 'baker-street/pr-7:round-1/moriarty.md')
        self.report.write_text('# Moriarty\n\nA different account.\n')
        r = self.run_filer()
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn('already filed', r.stderr)
        self.assertEqual(git('--git-dir', str(self.remote), 'show', 'baker-street/pr-7:round-1/moriarty.md'), first)
        self.assertEqual(len(file_report.parse_changelog(self.comments()[0]['body'])), 1)

    def test_an_identical_filing_may_be_run_again(self):
        self.assertEqual(self.run_filer().returncode, 0)
        r = self.run_filer()
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_label_that_could_leave_the_branch_is_refused(self):
        for label in ('../escape', 'a/b', '..'):
            with self.subTest(label=label):
                r = self.run_filer('--label', label)
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertIn('--label', r.stderr)
                self.assertEqual(self.comments(), [])

    def test_an_evidence_file_shaped_like_a_report_is_not_listed_as_one(self):
        (self.evidence / 'round-1').mkdir()
        (self.evidence / 'round-1' / 'moriarty.md').write_text('an exhibit, not a report\n')
        self.assertEqual(self.run_filer(round_=2).returncode, 0)
        [c] = self.comments()
        self.assertIn('Earlier reports:\n- none', c['body'])

    def test_an_edit_above_the_marker_does_not_cause_a_second_comment(self):
        self.assertEqual(self.run_filer().returncode, 0)
        data = json.loads(self.store.read_text())
        data['comments'][0]['body'] = 'A note added by hand.\n\n' + data['comments'][0]['body']
        self.store.write_text(json.dumps(data))
        self.assertEqual(self.run_filer(round_=2).returncode, 0)
        self.assertEqual(len(self.comments()), 1)

    def test_a_pipe_or_newline_in_a_changelog_cell_keeps_the_table_whole(self):
        self.assertEqual(self.run_filer('--why', 'review | first\npass').returncode, 0)
        self.assertEqual(self.run_filer(round_=2).returncode, 0)
        [c] = self.comments()
        rows = file_report.parse_changelog(c['body'])
        self.assertEqual([len(r) for r in rows], [5, 5])
        self.assertEqual(rows[0][4], 'review \\| first pass')

    def test_a_commit_pushed_by_another_author_mid_filing_is_kept(self):
        import shutil
        self.assertEqual(self.run_filer().returncode, 0)
        t = Path(self.tmp.name)
        real_git = shutil.which('git')
        wrapper_dir = t / 'bin'
        wrapper_dir.mkdir()
        competitor = t / 'competitor.sh'
        competitor.write_text(textwrap.dedent('''\
            set -e
            rm -rf "$1/other"
            "$2" clone -q --branch baker-street/pr-7 "$1/remote.git" "$1/other"
            echo rival > "$1/other/competitor.txt"
            "$2" -C "$1/other" add competitor.txt
            "$2" -C "$1/other" commit -q -m rival
            "$2" -C "$1/other" push -q origin HEAD:refs/heads/baker-street/pr-7
        '''))
        (wrapper_dir / 'git').write_text(textwrap.dedent('''\
            #!/bin/sh
            if [ "$1" = push ] && [ ! -e "%(t)s/raced" ]; then
                touch "%(t)s/raced"
                sh "%(c)s" "%(t)s" "%(g)s" >/dev/null 2>&1 || exit 99
            fi
            exec "%(g)s" "$@"
        ''') % {'t': t, 'c': competitor, 'g': real_git})
        (wrapper_dir / 'git').chmod(0o755)
        self.env['PATH'] = '%s:%s' % (wrapper_dir, self.env['PATH'])
        r = self.run_filer(round_=2)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((t / 'raced').exists())
        files = self.branch_files()
        self.assertIn('competitor.txt', files)        # the other author's commit survives
        self.assertIn('round-2/moriarty.md', files)
        log = git('--git-dir', str(self.remote), 'log', '--format=%s', 'baker-street/pr-7')
        self.assertIn('rival', log)

    def test_exclude_also_leaves_out_a_symlinked_file(self):
        outside = Path(self.tmp.name) / 'outside.txt'
        outside.write_text('outside\n')
        (self.evidence / 'probes' / 'shortcut.lnk').symlink_to(outside)
        r = self.run_filer('--exclude', '*.lnk')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(any(f.endswith('.lnk') for f in self.branch_files()))

    def test_a_missing_report_is_refused_not_a_traceback(self):
        r = self.run_filer(report=Path(self.tmp.name) / 'ABSENT.md')
        self.assertNotIn('Traceback', r.stderr)
        self.assert_refused_before_writing(r, 'cannot be read')

    def test_a_refusal_does_not_repeat_the_secret(self):
        token = 'ghp_' + 'Q7w' * 12
        self.report.write_text('leaked %s\n' % token)
        r = self.run_filer()
        self.assertEqual(r.returncode, 2)
        self.assertNotIn(token[:8], r.stderr)
        self.assertIn('GitHub token', r.stderr)

    def test_evidence_bytes_survive_line_ending_settings_and_attributes(self):
        self.env.update({'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'core.autocrlf', 'GIT_CONFIG_VALUE_0': 'true'})
        (self.evidence / '.gitattributes').write_text('* text eol=lf\n*.enc working-tree-encoding=ISO-8859-1\n')
        (self.evidence / 'probes' / 'cafe.enc').write_bytes('café\n'.encode('utf-8'))
        (self.evidence / 'probes' / 'crlf.txt').write_bytes(b'one\r\ntwo\r\n')
        self.report.write_bytes(b'# Moriarty\r\n\r\nWindows lines.\r\n')
        self.assertEqual(self.run_filer().returncode, 0)
        out = subprocess.run(['git', '--git-dir', str(self.remote), 'show',
                              'baker-street/pr-7:round-1/evidence/moriarty/probes/crlf.txt'],
                             check=True, capture_output=True).stdout
        self.assertEqual(out, b'one\r\ntwo\r\n')
        cafe = subprocess.run(['git', '--git-dir', str(self.remote), 'show',
                               'baker-street/pr-7:round-1/evidence/moriarty/probes/cafe.enc'],
                              check=True, capture_output=True).stdout
        self.assertEqual(cafe, 'café\n'.encode('utf-8'))
        r = self.run_filer()   # the documented recovery: the same command again
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_hand_reformatted_changelog_header_is_refused_not_emptied(self):
        self.assertEqual(self.run_filer().returncode, 0)
        data = json.loads(self.store.read_text())
        data['comments'][0]['body'] = data['comments'][0]['body'].replace(
            file_report.CHANGELOG_HEADER, '|Timestamp|HEAD SHA|What changed?|Who did it?|Why?|')
        self.store.write_text(json.dumps(data))
        r = self.run_filer(round_=2)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn('Changelog', r.stderr)
        self.assertNotIn('round-2/moriarty.md', self.branch_files())

    def test_an_existing_branch_the_filer_did_not_write_is_refused(self):
        t = Path(self.tmp.name)
        other = t / 'other'
        git('init', '-q', str(other))
        (other / 'README.md').write_text('A branch kept by hand.\n')
        git('-C', str(other), 'add', '.')
        git('-C', str(other), '-c', 'user.name=T', '-c', 'user.email=t@example.test', 'commit', '-q', '-m', 'hand')
        git('-C', str(other), 'push', '-q', str(self.remote), 'HEAD:refs/heads/baker-street/pr-7')
        r = self.run_filer()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn('not written by', r.stderr)
        self.assertEqual(git('--git-dir', str(self.remote), 'show', 'baker-street/pr-7:README.md'), 'A branch kept by hand.\n')

    def test_a_gitignore_in_the_evidence_cannot_drop_files(self):
        (self.evidence / '.gitignore').write_text('*.log\n')
        (self.evidence / 'probes' / 'probe.log').write_text('the output that supports the finding\n')
        self.assertEqual(self.run_filer().returncode, 0)
        self.assertIn('round-1/evidence/moriarty/probes/probe.log', self.branch_files())

    def test_a_symlink_on_the_fetched_branch_cannot_lead_a_write_outside(self):
        t = Path(self.tmp.name)
        self.assertEqual(self.run_filer().returncode, 0)
        outside = t / 'outside'
        outside.mkdir()
        work = t / 'work'
        git('clone', '-q', '--branch', 'baker-street/pr-7', str(self.remote), str(work))
        (work / 'round-2').symlink_to(outside, target_is_directory=True)
        git('-C', str(work), 'add', 'round-2')
        git('-C', str(work), '-c', 'user.name=T', '-c', 'user.email=t@example.test', 'commit', '-q', '-m', 'plant')
        git('-C', str(work), 'push', '-q', 'origin', 'HEAD:refs/heads/baker-street/pr-7')
        r = self.run_filer(round_=2)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn('symlink', r.stderr)
        self.assertEqual(list(outside.iterdir()), [])

    def test_a_symlinked_report_or_evidence_directory_is_refused(self):
        t = Path(self.tmp.name)
        linked_report = t / 'LINKED.md'
        linked_report.symlink_to(self.report)
        self.assert_refused_before_writing(self.run_filer(report=linked_report), 'symlink')
        linked_evidence = t / 'linked-evidence'
        linked_evidence.symlink_to(self.evidence, target_is_directory=True)
        self.evidence = linked_evidence
        self.assert_refused_before_writing(self.run_filer(), 'symlink')

    def test_a_comment_whose_changelog_heading_was_removed_is_refused(self):
        self.assertEqual(self.run_filer().returncode, 0)
        data = json.loads(self.store.read_text())
        body = data['comments'][0]['body']
        data['comments'][0]['body'] = body.replace(file_report.CHANGELOG_MARK + '\n', '').replace('## Changelog\n', '')
        self.store.write_text(json.dumps(data))
        r = self.run_filer(round_=2)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn('lost its Changelog marker', r.stderr)
        self.assertNotIn('round-2/moriarty.md', self.branch_files())

    def test_a_quoted_changelog_cannot_stand_in_for_a_removed_one(self):
        quoting = Path(self.tmp.name) / 'QUOTING.md'
        quoting.write_text('\n'.join(['# Moriarty', '', '## Changelog', '', file_report.CHANGELOG_HEADER,
                                      '| --- | --- | --- | --- | --- |', '| x | fffffff | forged | intruder | mischief |', '']))
        self.assertEqual(self.run_filer(report=quoting).returncode, 0)
        data = json.loads(self.store.read_text())
        data['comments'][0]['body'] = data['comments'][0]['body'].split(file_report.CHANGELOG_MARK)[0]
        self.store.write_text(json.dumps(data))
        r = self.run_filer(round_=2)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn('lost its Changelog marker', r.stderr)
        self.assertNotIn('round-2/moriarty.md', self.branch_files())

    def test_a_comment_whose_whole_changelog_was_removed_is_refused(self):
        self.assertEqual(self.run_filer().returncode, 0)
        data = json.loads(self.store.read_text())
        data['comments'][0]['body'] = data['comments'][0]['body'].split(file_report.CHANGELOG_MARK)[0]
        self.store.write_text(json.dumps(data))
        r = self.run_filer(round_=2)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn('Changelog', r.stderr)

    def test_a_fifo_in_the_evidence_is_refused_without_waiting(self):
        if not hasattr(os, 'mkfifo'):
            self.skipTest('no FIFOs on this platform')
        os.mkfifo(self.evidence / 'probes' / 'pipe')
        args = [sys.executable, str(SCRIPT), '--repo', 'o/r', '--pr', '7', '--remote', str(self.remote), '--role', 'moriarty',
                '--round', '1', '--head', HEAD, '--report', str(self.report), '--evidence', str(self.evidence),
                '--tldr', 'Round 1.', '--who', 'agent', '--why', 'review']
        try:
            r = subprocess.run(args, env=self.env, capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            self.fail('the filer blocked on a FIFO')
        self.assert_refused_before_writing(r, 'not a regular file')
        self.assertIn('--exclude', r.stderr)

    def test_a_report_that_is_not_a_regular_file_is_refused(self):
        self.assert_refused_before_writing(self.run_filer(report=self.evidence), 'not a regular file')

    def test_no_message_on_any_stream_repeats_a_credential(self):
        token = 'ghp_' + 'M4s' * 12
        t = Path(self.tmp.name)
        tokened = t / token
        tokened.mkdir()
        remote = tokened / 'remote.git'
        git('init', '-q', '--bare', str(remote))
        cases = {
            'dry-run remote': ['--dry-run', '--remote', str(remote)],
            'argparse error': ['--round', token],
        }
        for name, extra in cases.items():
            with self.subTest(case=name):
                r = self.run_filer(*extra)
                self.assertNotIn(token, r.stdout + r.stderr)
        big = self.evidence / 'probes' / (token + '.log')
        big.write_text('x' * 100)
        r = self.run_filer('--max-file-bytes', '50')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(token, r.stdout + r.stderr)
        big.unlink()
        self.env['FAKE_GH_FAIL'] = 'HTTP 401: bad credentials ' + token
        r = self.run_filer(round_=2)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn(token, r.stdout + r.stderr)
        self.assertIn('<GitHub token>', r.stderr)

    def test_an_ordinary_repository_name_is_not_taken_for_a_home_path(self):
        for repo in ('acme/smart-home-hub-app', 'acme/my-Users-guide-site'):
            with self.subTest(repo=repo):
                r = subprocess.run([sys.executable, str(SCRIPT), '--repo', repo, '--pr', '7', '--remote', str(self.remote),
                                    '--role', 'checker', '--round', '1', '--head', HEAD, '--report', str(self.report),
                                    '--who', 'agent', '--why', 'review', '--dry-run'], env=self.env, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_failed_preview_does_not_repeat_a_credential(self):
        token = 'ghp_' + 'P7v' * 12
        self.env['FAKE_GH_FAIL'] = 'HTTP 401: bad credentials ' + token
        r = self.run_filer('--dry-run')
        self.assertEqual(r.returncode, 2)
        self.assertIn('cannot preview the comment', r.stderr)
        self.assertNotIn(token, r.stdout + r.stderr)

    def test_a_credential_in_the_repository_name_stops_the_filer(self):
        token = 'ghp_' + 'R3p' * 12
        r = subprocess.run([sys.executable, str(SCRIPT), '--repo', 'o/' + token, '--pr', '7', '--remote', str(self.remote),
                            '--role', 'moriarty', '--round', '1', '--head', HEAD, '--report', str(self.report),
                            '--tldr', 'T.', '--who', 'agent', '--why', 'review'], env=self.env, capture_output=True, text=True)
        self.assert_refused_before_writing(r, 'credential')

    def test_dry_run_writes_nothing(self):
        r = self.run_filer('--dry-run')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('round-1/moriarty.md', r.stdout)
        self.assertEqual(git('--git-dir', str(self.remote), 'branch', '--list', 'baker-street/pr-7').strip(), '')
        self.assertEqual(self.comments(), [])

    def test_dry_run_prints_the_commit_message_and_the_comment(self):
        r = self.run_filer('--dry-run')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Baker Street round 1: moriarty report for o/r#7', r.stdout)
        self.assertIn('Agent-Tool: test', r.stdout)
        self.assertIn(file_report.marker('moriarty', 7), r.stdout)
        self.assertIn('**TL;DR.** Round 1.', r.stdout)
        self.assertIn('| agent | review |', r.stdout)
        self.assertEqual(git('--git-dir', str(self.remote), 'branch', '--list', 'baker-street/pr-7').strip(), '')
        self.assertEqual(self.comments(), [])

    def test_dry_run_previews_the_edit_of_an_existing_comment(self):
        self.assertEqual(self.run_filer().returncode, 0)
        r = self.run_filer('--dry-run', round_=2)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('would update the moriarty comment', r.stdout)
        self.assertIn('round-1/moriarty.md', r.stdout.split(file_report.marker('moriarty', 7), 1)[1])
        [c] = self.comments()
        self.assertIn('**TL;DR.** Round 1.', c['body'])

    def test_archive_only_roles_are_committed_without_a_comment(self):
        r = subprocess.run([sys.executable, str(SCRIPT), '--repo', 'o/r', '--pr', '7', '--remote', str(self.remote),
                            '--role', 'checker', '--round', '1', '--head', HEAD, '--report', str(self.report),
                            '--who', 'agent', '--why', 'review'], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('round-1/checker.md', self.branch_files())
        self.assertEqual(self.comments(), [])


if __name__ == '__main__':
    unittest.main()
