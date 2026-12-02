"""Prepare a GitHub review whose verdict and findings belong to one examined head."""

from __future__ import annotations

import hashlib
import json
import re

EVENTS = {
    'READY': ('APPROVE', 'APPROVED'),
    'CHANGES_REQUIRED': ('REQUEST_CHANGES', 'CHANGES_REQUESTED'),
    'BLOCKED': ('REQUEST_CHANGES', 'CHANGES_REQUESTED'),
    'INVESTIGATION_REQUIRED': ('COMMENT', 'COMMENTED'),
}
HUNK = re.compile(r'^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@')


def read_record(path, clean, unique):
    """Admit one bounded review summary and its right-side inline findings."""
    if path.is_symlink() or not path.is_file():
        raise ValueError('The formal review must be an ordinary file.')
    with path.open('rb') as stream:
        data = stream.read(32_769)
    if len(data) > 32_768:
        raise ValueError('The formal review exceeds 32 KiB.')
    record = json.loads(data.decode('utf-8'), object_pairs_hook=unique)
    if not isinstance(record, dict) or set(record) != {'basis', 'summary', 'comments'}:
        raise ValueError('Supply the examined basis, formal summary and inline finding list.')
    basis = record['basis']
    if (not isinstance(basis, dict) or set(basis) != {'base', 'title', 'body_sha256'}
            or not all(text(value) for value in basis.values())
            or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', basis['base'])
            or not re.fullmatch(r'[0-9a-f]{64}', basis['body_sha256'])):
        raise ValueError('Supply the examined base, title and SHA-256 of the PR description.')
    summary, comments = record['summary'], record['comments']
    if not text(summary) or not isinstance(comments, list):
        raise ValueError('Supply a nonempty summary and an inline finding list.')
    findings, seen = [], set()
    for comment in comments:
        if not isinstance(comment, dict) or set(comment) != {'path', 'line', 'body'}:
            raise ValueError('Each inline finding requires path, line and body.')
        path, line, body = comment['path'], comment['line'], comment['body']
        if not text(path) or not text(body) or type(line) is not int or line < 1:
            raise ValueError('Each inline finding requires a path, positive line and body.')
        path = clean(path, 'inline path')
        if (path, line) in seen:
            raise ValueError('An inline finding repeats a path and line.')
        seen.add((path, line))
        findings.append({'path': path, 'line': line, 'side': 'RIGHT', 'body': clean(body, 'inline finding')})
    return basis, clean(summary.strip(), 'formal review summary'), findings


def text(value):
    return isinstance(value, str) and bool(value.strip()) and '\0' not in value


def additions(patch):
    """Return the new line numbers of the supplied unified diff's additions."""
    right = None
    for position, row in enumerate(patch.split('\n')):
        match = HUNK.match(row)
        if match:
            right = int(match[1])
        elif right is not None and row.startswith(('+', ' ')):
            if row.startswith('+'):
                yield right, position
            right += 1


def check_anchors(findings, files):
    by_path = {entry['filename']: dict(additions(entry.get('patch') or '')) for entry in files}
    positions = {}
    for finding in findings:
        path, line = finding['path'], finding['line']
        position = by_path.get(path, {}).get(line)
        if position is None:
            raise ValueError(f'Inline finding at {path}:{line} is not on a changed line.')
        positions[path, line] = position
    return positions


def check_basis(pull, basis):
    if pull['state'] != 'open':
        raise ValueError('The pull request is no longer open.')
    observed = {'base': pull['base']['sha'], 'title': pull['title'],
                'body_sha256': hashlib.sha256((pull['body'] or '').encode('utf-8')).hexdigest()}
    if observed != basis:
        raise ValueError('The pull request base, title, or description differs from the examined basis.')


def payload(args, case_url):
    basis, summary, findings = args.formal_record
    event, _ = EVENTS[args.case_prose.verdict]
    marker = f'<!-- baker-street:formal-review pr={args.pr} round={args.round} head={args.head} -->'
    identity = json.dumps([basis, summary, event, findings], sort_keys=True, ensure_ascii=True)
    digest = hashlib.sha256(identity.encode()).hexdigest()
    body = f'{summary}\n\n[Baker Street case]({case_url})\n\n{marker}\n<!-- baker-street:review-input:{digest} -->'
    return {'commit_id': args.head, 'event': event, 'body': body, 'comments': findings}, marker


def matching_review(reviews, actor, marker, expected, state):
    matches = [review for review in reviews if review.get('user', {}).get('login') == actor
               and marker in (review.get('body') or '').splitlines()]
    if not matches:
        return None
    if len(matches) != 1:
        raise RuntimeError('More than one formal review carries this examination marker.')
    review = matches[0]
    if any(review.get(key) != expected[key] for key in ('body', 'commit_id')) or review.get('state') != state:
        raise RuntimeError('The formal review marker already belongs to a different or dismissed review.')
    return review


def check_published_comments(comments, expected, head, positions):
    keys = {(item['path'], item['body'], item['line']) for item in expected}
    observed = set()
    for comment in comments:
        if comment.get('original_commit_id') != head or comment.get('side') not in ('RIGHT', None):
            raise RuntimeError('GitHub did not confirm all inline findings at the examined lines.')
        entry = comment['path'], comment['body']
        line = comment.get('original_line') or comment.get('line')
        if line is not None:
            observed.add((*entry, line))
        else:
            position = comment.get('original_position')
            observed.update(key for key in keys if key[:2] == entry and positions[key[0], key[2]] == position)
    if observed != keys or len(comments) != len(keys):
        raise RuntimeError('GitHub did not confirm all inline findings at the examined lines.')
