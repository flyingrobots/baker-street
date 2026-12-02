"""File the checked papers through the Agency's existing publication instrument."""

import argparse
from pathlib import Path
import re
import sys
import tempfile

from . import build_case, file_report
from .examination_process import ExaminationError, REPLY_LIMIT
from .examination_source import capture, check_target, digest, read_bounded
from .examine_pull import json_file

REPORT_LIMIT = 16 * 1024
EXPECTED_PHASES = {
    'triage': ('holmes', 'adjudicate', 'checker'),
    'focused': ('watson', 'holmes', 'moriarty', 'adjudicate', 'recall', 'checker'),
    'standard': ('watson', 'holmes', 'moriarty', 'adjudicate', 'recall', 'checker'),
}


def literal(text):
    """Redact before neutralising model-written public prose."""
    clean = file_report.case_text(text, 'model testimony').replace('@', '＠')
    return re.sub(r'([\\<>&#`\[\]*_~|])', r'\\\1', clean)


def manuscript(record, repository, number, round_, names):
    notes = record['notes']
    basis = record['header']['sealed_basis']
    lines = [
        f"Decision: `{record['decision']}`.",
        f"Examined head `{basis['head']}` and base `{basis['base']}`.",
        f"Comparison merge base: `{basis['merge_base'] or 'unavailable'}`.",
        'The decision checker read the sealed patches and testimony in a fresh context.',
        literal(notes['scope']),
        literal(notes['verdict_reason']),
    ]
    if notes['limitation']:
        lines.append(literal(notes['limitation']))
    introduction = list(lines)
    if record['findings']:
        lines.append('## Findings')
    for finding in record['findings']:
        lines.append(f"- {literal(finding['id'])} · {finding['disposition']} · {literal(finding['mechanism'])}")
        if finding['sources']:
            lines.append('  ' + literal(', '.join(finding['sources'])))
    root = f'https://github.com/{repository}/blob/baker-street/pr-{number}/round-{round_}/evidence/report'
    repairs = notes.get('repair_menu', [])
    if record['path_to_ready']:
        lines.append('Findings to resolve: ' + literal(', '.join(record['path_to_ready'])))
    if notes.get('investigations_needed'):
        lines.append('## Further examination')
        lines.extend('- ' + literal(item) for item in notes['investigations_needed'])
    if repairs:
        lines.append('The proposed repairs and acceptance checks are in the full case.')
    reports = '\n'.join(f'- [{name.capitalize()}]({root}/{name}.md)' for name in names)
    links = ('<details>\n<summary>Full case, investigators and decision check</summary>\n\n'
             + f'- [Full case]({root}/CASE_FILE.md)\n' + reports + '\n\n</details>')
    report = '\n\n'.join([*lines, links]) + '\n'
    if len(report.encode()) <= REPORT_LIMIT:
        return report
    shortened = '\n\n'.join([
        *introduction,
        'The complete findings, repairs and investigation obligations are in the full case below.',
        links,
    ]) + '\n'
    if len(shortened.encode()) > REPORT_LIMIT:
        raise ExaminationError('The public report introduction exceeds its allowance.')
    return shortened


def admitted(directory, repository, number, head, instructions):
    record = read_bounded(directory / 'case.json', REPLY_LIMIT * 3)
    build_case.validate(record)
    header = record['header']
    basis = header['sealed_basis']
    notes = record['notes']
    expected = EXPECTED_PHASES[header['tier']]
    if (header.get('target') != f'https://github.com/{repository}/pull/{number}'
            or basis.get('head') != head or basis.get('instructions_sha') != instructions
            or header.get('reviewer_basis') != 'FRESH_AGENT'
            or header.get('round') != 1 or header.get('prior_case') != 'NONE'
            or notes.get('phase_receipts') != list(expected) or not notes.get('checker')
            or 'checked_before_cancellation' in notes or notes.get('cancelled_while_closing')
            or notes.get('checked_decision') != record['decision']
            or record['decision'] not in ('READY', 'CHANGES_REQUIRED', 'INVESTIGATION_REQUIRED', 'BLOCKED')):
        raise ExaminationError('The artifact does not contain the commissioned checked examination.')
    snapshot = read_bounded(directory / 'source.json', REPLY_LIMIT * 2)
    if build_case.identity(snapshot) != basis.get('snapshot_sha256'):
        raise ExaminationError('The source snapshot differs from its recorded receipt.')
    papers = directory / 'papers'
    manifest = read_bounded(papers / 'manifest.json')
    case_id = build_case.identity(record)
    if manifest.get('current') != case_id:
        raise ExaminationError('The canonical papers do not match the case record.')
    for name, rendered in build_case.render(record).items():
        if safe_text(papers / name, REPLY_LIMIT * 4) != rendered:
            raise ExaminationError('A canonical paper differs from its recorded edition.')
    return record, expected


def safe_text(path, bound):
    if path.is_symlink() or not path.is_file():
        raise ExaminationError('A public paper must be an ordinary file.')
    with path.open('rb') as stream:
        data = stream.read(bound + 1)
    if len(data) > bound:
        raise ExaminationError('A public paper exceeds its byte allowance.')
    return data.decode('utf-8')


def publish(args, fetch=capture, file_papers=file_report.main):
    check_target(args.repo, args.pr, args.head)
    if type(args.round) is not int or args.round != 1:
        raise ExaminationError('This workflow files the first public case only.')
    record, expected = admitted(args.source, args.repo, args.pr, args.head, args.instructions_sha)
    fresh = fetch(args.repo, args.pr, args.head)
    basis = record['header']['sealed_basis']
    if (fresh['head'] != basis['head'] or fresh['base'] != basis['base']
            or fresh['merge_base'] != basis['merge_base']
            or fresh['title'] != basis['title'] or digest(fresh['body']) != basis['body_sha256']):
        raise ExaminationError('The pull request particulars have changed since the examination.')
    if not args.publish and not args.preview:
        return 0
    notes = record['notes']
    publication = notes['publication']
    with tempfile.TemporaryDirectory(prefix='baker-street-filing-') as temp:
        directory = Path(temp)
        testimony = directory / 'testimony'
        testimony.mkdir()
        reports = tuple(phase for phase in expected if phase != 'adjudicate')
        for phase in reports:
            text = safe_text(args.source / 'testimony' / (phase + '.md'), 11 * 1024)
            if notes.get('testimony_sha256', {}).get(phase) != digest(text):
                raise ExaminationError('A testimony differs from its recorded receipt.')
            (testimony / (phase + '.md')).write_text(literal(text) + '\n', encoding='utf-8')
        canonical_case = build_case.render(record)['CASE_FILE.md']
        public_case = file_report.case_text(canonical_case, 'full case')
        (testimony / 'CASE_FILE.md').write_text(public_case, encoding='utf-8')
        report = directory / 'report.md'
        report.write_text(manuscript(record, args.repo, args.pr, args.round, reports), encoding='utf-8')
        prose = directory / 'prose.json'
        json_file(prose, {
            'title': literal(publication['title']), 'opening': literal(publication['opening']),
            'closing': literal(publication['closing']), 'update': None,
            'verdict': record['decision'],
        })
        formal = directory / 'formal.json'
        json_file(formal, {
            'basis': {key: basis[key] for key in ('base', 'title', 'body_sha256')},
            'summary': literal(publication['summary']), 'comments': [],
        })
        command = [
            '--repo', args.repo, '--pr', str(args.pr), '--head', args.head,
            '--round', str(args.round), '--role', 'report', '--report', str(report),
            '--case-post', str(prose), '--formal-review', str(formal),
            '--who', 'Baker Street · fresh-context decision check',
            '--why', 'Examine the sealed pull request papers', '--evidence', str(testimony),
        ]
        if args.preview:
            command.append('--dry-run')
        return file_papers(command)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--pr', required=True, type=int)
    parser.add_argument('--head', required=True)
    parser.add_argument('--instructions-sha', required=True)
    parser.add_argument('--round', type=int, default=1)
    authority = parser.add_mutually_exclusive_group()
    authority.add_argument('--publish', action='store_true')
    authority.add_argument('--preview', action='store_true')
    args = parser.parse_args()
    try:
        return publish(args)
    except ExaminationError as error:
        print(str(error), file=sys.stderr)
        return 2
    except (KeyError, OSError, TypeError, ValueError):
        print('The examination could not be admitted for publication.', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
