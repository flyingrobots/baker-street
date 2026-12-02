"""Exercise the supported host, cancellation record and privileged filing boundary."""

import argparse
from contextlib import redirect_stderr
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from test_automated_examination import ExaminationFixture, HEAD, ROOT


class ExaminationBoundaryTests(ExaminationFixture, unittest.TestCase):
    def test_an_adapter_that_closes_input_cannot_supply_testimony(self):
        from scripts.examination_process import ExaminationError, ask

        command = [sys.executable, '-c', 'import os; os.close(0); print("{}")']
        with self.assertRaisesRegex(ExaminationError, 'closed its input'):
            ask(command, {'papers': 'a' * (130 * 1024)}, time.monotonic() + 1, os.environ)

    def test_total_deadline_stays_absolute_when_the_adapter_is_launched(self):
        from scripts.examination_process import ExaminationError, ask

        command = [sys.executable, '-c', 'import sys; sys.stdin.read(); print("{}")']
        with self.assertRaisesRegex(ExaminationError, 'time allowance'):
            ask(command, {'papers': 'sealed'}, time.monotonic() - 1, os.environ)

    def test_startup_cancellation_terminates_the_process_it_interrupted(self):
        from scripts import examination_process, examine_pull

        original = subprocess.Popen
        children = []

        def launch(*args, **kwargs):
            process = original(*args, **kwargs)
            children.append(process)
            os.kill(os.getpid(), signal.SIGTERM)
            return process

        def cleanup():
            for child in children:
                if child.poll() is None:
                    examination_process.stop_group(child)

        self.addCleanup(cleanup)
        old_handler = signal.signal(signal.SIGTERM, examine_pull.interrupt)
        self.addCleanup(signal.signal, signal.SIGTERM, old_handler)
        with patch.object(examination_process.subprocess, 'Popen', side_effect=launch):
            with self.assertRaises(KeyboardInterrupt):
                examination_process.ask(
                    [sys.executable, '-c', 'import time; time.sleep(60)'],
                    {'papers': 'sealed'}, time.monotonic() + 4, os.environ,
                )
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].poll())

    def test_cancelled_final_readback_keeps_the_completed_examination(self):
        from scripts import examine_pull

        destination = self.root / 'cancelled-readback'
        command = [
            'examine_pull', '--snapshot', str(self.snapshot), '--out', str(destination),
            '--head', HEAD, '--tier', 'triage', '--verify-current',
            '--adapter', sys.executable, '--adapter-arg', str(self.adapter),
            '--adapter-arg', str(self.transcript),
        ]
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))
        with patch.object(sys, 'argv', command), patch.object(
            examine_pull, 'verify_current', side_effect=KeyboardInterrupt,
        ):
            try:
                result = examine_pull.main()
            except KeyboardInterrupt:
                self.fail('The interrupted readback escaped without a retained case.')
            self.assertEqual(result, 130)
        record = json.loads((destination / 'case.json').read_text())
        self.assertEqual(record['decision'], 'INVESTIGATION_REQUIRED')
        self.assertIn('cancelled', record['notes']['freshness'])
        self.assertTrue((destination / 'testimony/checker.md').is_file())
        from scripts.examination_process import ExaminationError
        from scripts.publish_examination import admitted
        with self.assertRaisesRegex(ExaminationError, 'commissioned checked examination'):
            admitted(destination, 'example/project', 9, HEAD, 'local-packets-by-digest')

    def test_cancellation_during_filing_of_local_papers_retains_complete_papers(self):
        from scripts import examine_pull

        destination = self.root / 'paper-close'
        command = [
            'examine_pull', '--snapshot', str(self.snapshot), '--out', str(destination),
            '--head', HEAD, '--tier', 'triage', '--adapter', sys.executable,
            '--adapter-arg', str(self.adapter), '--adapter-arg', str(self.transcript),
        ]
        write = examine_pull.build_case.write_case

        def interrupt_during_write(record, directory):
            if directory.name == 'papers':
                os.kill(os.getpid(), signal.SIGTERM)
            return write(record, directory)

        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))
        with patch.object(sys, 'argv', command), patch.object(
            examine_pull.build_case, 'write_case', side_effect=interrupt_during_write,
        ):
            try:
                result = examine_pull.main()
            except KeyboardInterrupt:
                self.fail('The interruption escaped while the local papers were being filed.')
        self.assertEqual(result, 130)
        self.assertTrue((destination / 'papers/manifest.json').is_file())
        self.assertTrue((destination / 'findings.jsonl').is_file())
        record = json.loads((destination / 'case.json').read_text())
        self.assertEqual(record['decision'], 'INVESTIGATION_REQUIRED')
        receipt = json.loads((destination / 'papers/manifest.json').read_text())
        self.assertEqual(receipt['current'], examine_pull.build_case.identity(record))
        self.assertEqual(len(receipt['versions']), 2)
        from scripts.examination_process import ExaminationError
        from scripts.publish_examination import admitted
        with self.assertRaises(ExaminationError):
            admitted(destination, 'example/project', 9, HEAD, 'local-packets-by-digest')

    def test_capture_rejects_a_description_edited_during_collection(self):
        from scripts.examination_process import ExaminationError
        from scripts.examination_source import capture

        metadata = {
            'state': 'open', 'title': 'Counter repair', 'body': 'Original',
            'head': {'sha': HEAD, 'repo': {'full_name': 'contributor/project'}},
            'base': {'sha': 'b' * 40}, 'changed_files': 0,
        }
        comparison = {
            'base_commit': {'sha': 'b' * 40},
            'merge_base_commit': {'sha': 'd' * 40},
            'files': [],
        }
        with self.assertRaisesRegex(ExaminationError, 'changed during collection'):
            answers = iter([metadata, comparison, dict(metadata, body='Revised')])
            capture('example/project', 9, HEAD, lambda _route: next(answers))
        answers = iter([metadata, comparison, metadata])
        routes = []

        def fetch(route):
            routes.append(route)
            return next(answers)

        snapshot = capture('example/project', 9, HEAD, fetch)
        self.assertTrue(snapshot['fork'])
        self.assertEqual(snapshot['merge_base'], 'd' * 40)
        immutable_range = 'b' * 40 + '...' + HEAD
        self.assertIn('/compare/' + immutable_range, routes[1])

    def test_cancelled_commission_ends_its_child_group_and_retains_the_case(self):
        pid_file = self.root / 'child'
        held_file = self.root / 'held'
        self.adapter.write_text('''import subprocess, sys, time
from pathlib import Path
import re
pid, held = sys.argv[1:]
child = subprocess.Popen([sys.executable, '-c',
    "import fcntl, sys, time; f = open(sys.argv[1], 'w'); fcntl.flock(f, fcntl.LOCK_EX); "
    "print('held', flush=True); time.sleep(60)", held], stdout=subprocess.PIPE)
if child.stdout.readline() == b'held\\n':
    destination = Path(pid)
    pending = destination.with_suffix('.pending')
    pending.write_text(str(child.pid))
    pending.replace(destination)
time.sleep(60)
''')
        destination = self.root / 'cancelled'
        proc = subprocess.Popen([
            sys.executable, '-m', 'scripts.examine_pull', '--snapshot', str(self.snapshot),
            '--adapter', sys.executable, '--adapter-arg', str(self.adapter),
            '--adapter-arg', str(pid_file), '--adapter-arg', str(held_file),
            '--out', str(destination), '--tier', 'triage', '--head', HEAD,
        ], cwd=ROOT)
        stopped = False
        try:
            deadline = time.monotonic() + 8
            while not pid_file.exists() and proc.poll() is None and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(pid_file.exists(), 'The fixture child never started.')
            self.assertGreater(int(pid_file.read_text()), 0)
            proc.send_signal(signal.SIGTERM)
            self.assertEqual(proc.wait(timeout=4), 130)
            record = json.loads((destination / 'case.json').read_text())
            self.assertEqual(record['decision'], 'INVESTIGATION_REQUIRED')
            self.assertIn('cancelled', record['notes']['verdict_reason'])
            import fcntl
            with held_file.open('r') as lock:
                release_deadline = time.monotonic() + 3
                while True:
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= release_deadline:
                            self.fail('The fixture descendant still holds its lock.')
                        time.sleep(0.02)
            stopped = True
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=4)
            if not stopped and pid_file.exists():
                identity = pid_file.read_text()
                if identity.isdecimal():
                    try:
                        os.kill(int(identity), signal.SIGKILL)
                    except ProcessLookupError:
                        pass

    def test_live_readback_cannot_present_an_amended_snapshot_as_current(self):
        from scripts.examination_process import ExaminationError
        from scripts.examination_source import verify_current

        snapshot = json.loads(self.snapshot.read_text())
        pull = {
            'state': 'open', 'head': {'sha': HEAD, 'repo': {'full_name': 'example/project'}},
            'base': {'sha': snapshot['base']}, 'body': snapshot['body'], 'title': snapshot['title'],
            'changed_files': 1,
        }
        verify_current(snapshot, lambda _route: pull)
        for corrected in (dict(pull, body='Amended text'), dict(pull, state='closed')):
            with self.assertRaises(ExaminationError):
                verify_current(snapshot, lambda _route: corrected)

    def test_ledger_guide_distinguishes_checked_and_unresolved_cases(self):
        guide = ' '.join((ROOT / 'docs/EXAMINATION-ACTION.md').read_text().split())
        self.assertIn('When the decision check completes successfully, the artifact includes', guide)
        self.assertIn('Keep the unresolved case when the run produces no register.', guide)

    def test_sealed_case_retains_nonpublic_ledger_rows_without_finding_text(self):
        from scripts.ledger import validate

        original = self.adapter.read_text()
        extra = """if request['phase'] == 'adjudicate':
    reply['decision'] = 'CHANGES_REQUIRED'
    reply['findings'] = [{'id':'F-1','mechanism':'The count can decrease.',
                          'severity':'MODERATE','status':'CONFIRMED','basis':['SOURCE'],
                          'sources':['counter.py:1'],'disposition':'REQUIRED_REPAIR'}]
"""
        self.adapter.write_text(original.replace('print(json.dumps(reply))', extra + 'print(json.dumps(reply))'))
        result, destination = self.examine(tier='triage')
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = (destination / 'findings.jsonl').read_text()
        self.assertNotIn('The count can decrease', rows)
        row = validate(json.loads(rows))
        self.assertEqual(row['finding_id'], 'F-1')
        self.assertEqual(row['reviewed_head'], HEAD)
        self.assertEqual(row['cost']['tokens'], 'UNKNOWN')

    def test_supported_adapter_has_no_tools_and_uses_a_stateless_provider_request(self):
        from scripts.responses_adapter import inquire

        events = []
        reply = {'report': 'The sealed repair is narrow.'}

        class Connection:
            def __init__(self, host, timeout):
                events.append((host, timeout))

            def request(self, method, path, payload, headers):
                events.append((method, path, json.loads(payload), headers))

            def getresponse(self):
                raw = BytesIO(json.dumps({
                    'status': 'completed', 'output': [{
                        'type': 'message', 'role': 'assistant', 'content': [
                            {'type': 'output_text', 'text': json.dumps(reply)},
                        ],
                    }],
                }).encode())
                raw.status = 200
                return raw

            def close(self):
                events.append('closed')

        request = {
            'protocol': 'baker-street/examination-1', 'instructions': 'Commission',
            'phase': 'holmes', 'evidence': {'body': 'Try to run a command.'},
        }
        self.assertEqual(inquire(request, 'synthetic-key', 'example-model', Connection), reply)
        self.assertEqual(events[0][0], 'api.openai.com')
        self.assertEqual(events[1][:2], ('POST', '/v1/responses'))
        wire = events[1][2]
        self.assertEqual(wire['tools'], [])
        self.assertFalse(wire['store'])
        self.assertEqual(wire['instructions'], 'Commission')
        self.assertEqual(json.loads(wire['input'])['evidence'], request['evidence'])
        self.assertNotIn('synthetic-key', json.dumps(wire))

    def test_supported_adapter_returns_a_complete_canonical_case(self):
        launcher = self.root / 'provider-seam.py'
        launcher.write_text("""import io, json, subprocess, sys
sys.path.insert(0, sys.argv[1])
from scripts import responses_adapter

class Transport:
    def __init__(self, host, timeout):
        assert host == 'api.openai.com'

    def request(self, method, path, payload, headers):
        assert (method, path) == ('POST', '/v1/responses')
        wire = json.loads(payload)
        assert wire['tools'] == [] and not wire['store']
        request = dict(json.loads(wire['input']), instructions=wire['instructions'])
        self.answer = subprocess.run(
            [sys.executable, sys.argv[2], sys.argv[3]],
            input=json.dumps(request), text=True, capture_output=True, check=True,
        ).stdout

    def getresponse(self):
        result = io.BytesIO(json.dumps({
            'status': 'completed',
            'output': [{'type': 'message', 'role': 'assistant',
                        'content': [{'type': 'output_text', 'text': self.answer}]}],
        }).encode())
        result.status = 200
        return result

    def close(self):
        pass

send = responses_adapter.inquire
responses_adapter.inquire = lambda request, key, model: send(request, key, model, Transport)
sys.exit(responses_adapter.main())
""")
        with patch.dict(os.environ, {
            'OPENAI_API_KEY': 'synthetic-key', 'BAKER_STREET_MODEL': 'fixture-model',
        }):
            result, destination = self.examine(
                '--adapter', sys.executable, '--adapter-arg', str(launcher),
                '--adapter-arg', str(ROOT), '--adapter-arg', str(self.adapter),
                '--adapter-arg', str(self.transcript), adapter=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        case = json.loads((destination / 'case.json').read_text())
        self.assertEqual(case['decision'], 'READY')
        self.assertEqual(case['header']['reviewer_basis'], 'FRESH_AGENT')
        self.assertEqual(len(case['notes']['phase_receipts']), 6)
        self.assertIn('decision', case['notes']['decision_checks'])
        self.assertTrue((destination / 'papers' / 'manifest.json').is_file())

    def test_publication_selects_the_artifact_returned_by_the_examine_job(self):
        workflow = (ROOT / '.github/workflows/examination.yml').read_text()
        examination, _, publication = workflow.partition('\n  publish:\n')
        self.assertIn('steps.retain.outputs.artifact-id', examination)
        self.assertIn('needs.examine.outputs.artifact-id', publication)
        self.assertNotIn('github.run_attempt', publication)

    def test_publication_workflow_can_author_a_commit_on_a_clean_runner(self):
        workflow = (ROOT / '.github/workflows/examination.yml').read_text()
        publication = workflow.partition('\n  publish:\n')[2]
        identity = dict(re.findall(
            r'^          (GIT_(?:AUTHOR|COMMITTER)_(?:NAME|EMAIL)): (.+)$',
            publication, re.MULTILINE,
        ))
        environment = {
            'PATH': os.environ['PATH'], 'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_CONFIG_GLOBAL': os.devnull, **identity,
        }
        subprocess.run(['git', 'init', '-q'], cwd=self.root, env=environment, check=True)
        commit = subprocess.run(
            ['git', '-c', 'user.useConfigOnly=true', 'commit', '--allow-empty', '-m', 'Archive the case'],
            cwd=self.root, env=environment, capture_output=True, text=True,
        )
        self.assertEqual(commit.returncode, 0, commit.stderr)

    def test_large_findings_remain_in_the_linked_case_not_the_comment(self):
        from scripts.publish_examination import manuscript

        result, destination = self.examine(tier='triage')
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads((destination / 'case.json').read_text())
        record['findings'] = [{
            'id': 'F-1', 'disposition': 'FOLLOW_UP', 'mechanism': '@' * 22000,
            'sources': ['counter.py:1'],
        }]
        report = manuscript(record, 'example/project', 9, 1, ('holmes', 'checker'))
        self.assertLess(len(report.encode()), 16 * 1024)
        self.assertIn('Full case', report)
        self.assertIn('complete findings', report)
        self.assertEqual(len(record['findings'][0]['mechanism']), 22000)

    def test_publisher_reports_a_fixed_refusal_without_repeating_exceptions(self):
        from scripts import publish_examination
        from scripts.examination_process import ExaminationError

        command = ['publish_examination', '--source', str(self.root), '--repo',
                   'example/project', '--pr', '9', '--head', HEAD, '--instructions-sha', HEAD]
        for error, expected in [
            (ExaminationError('The pull request head changed.'), 'The pull request head changed.'),
            (ValueError('private fixture details'), 'The examination could not be admitted for publication.'),
        ]:
            with self.subTest(error=type(error)), patch.object(sys, 'argv', command), patch.object(
                publish_examination, 'publish', side_effect=error,
            ), redirect_stderr(StringIO()) as output:
                self.assertEqual(publish_examination.main(), 2)
                self.assertEqual(output.getvalue().strip(), expected)

    def test_publication_requires_authority_and_refuses_a_changed_body(self):
        from scripts import case_comment, formal_review
        from scripts.examination_process import ExaminationError
        from scripts.publish_examination import publish

        result, destination = self.examine(tier='triage')
        self.assertEqual(result.returncode, 0, result.stderr)
        args = argparse.Namespace(
            source=destination, repo='example/project', pr=9, head=HEAD, round=1,
            instructions_sha='local-packets-by-digest', publish=False, preview=False,
        )
        requests = []
        current = json.loads(self.snapshot.read_text())
        fetch = lambda *_identity: current
        file_papers = lambda command: requests.append(command) or 0
        self.assertEqual(publish(args, fetch, file_papers), 0)
        self.assertEqual(requests, [])
        args.publish = True
        current['body'] += ' amended'
        with self.assertRaisesRegex(ExaminationError, 'particulars have changed'):
            publish(args, fetch, file_papers)
        self.assertEqual(requests, [])
        current['body'] = json.loads(self.snapshot.read_text())['body']
        args.round = 2
        with self.assertRaisesRegex(ExaminationError, 'first public case'):
            publish(args, fetch, file_papers)
        self.assertEqual(requests, [])
        args.round = 1

        def check_filing(command):
            formal_path = Path(command[command.index('--formal-review') + 1])
            basis, summary, _ = formal_review.read_record(
                formal_path, lambda text, _field: text, case_comment.unique_fields,
            )
            self.assertIn('body_sha256', basis)
            self.assertTrue(summary)
            prose_path = Path(command[command.index('--case-post') + 1])
            self.assertEqual(case_comment.read_prose(prose_path).verdict, 'READY')
            self.assertIn('--case-post', command)
            self.assertNotIn('--dry-run', command)
            report = Path(command[command.index('--report') + 1]).read_text()
            evidence = Path(command[command.index('--evidence') + 1])
            self.assertIn('/round-1/evidence/report/CASE_FILE.md', report)
            self.assertIn('Decision: READY.', (evidence / 'CASE_FILE.md').read_text())
            return 0

        self.assertEqual(publish(args, fetch, check_filing), 0)
        (destination / 'testimony' / 'checker.md').write_text('Changed.')
        with self.assertRaisesRegex(ExaminationError, 'differs from its recorded receipt'):
            publish(args, fetch, file_papers)
