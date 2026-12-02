"""Capture only inert GitHub pull-request data under a pinned identity."""

import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import sys

from .examination_process import ExaminationError, decode

MAX_BYTES = 64 * 1024
MAX_FILES = 40
REF = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')
REPO = re.compile(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+')
FILE_FIELDS = {'filename', 'previous_filename', 'status', 'patch', 'changes'}


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def read_bounded(path, limit=MAX_BYTES):
    with Path(path).open('rb') as source:
        data = source.read(limit + 1)
    if len(data) > limit:
        raise ExaminationError('The recorded evidence exceeds its allowance.')
    return decode(data)


def check_target(repository, number, head):
    if (not isinstance(repository, str) or not REPO.fullmatch(repository)
            or repository.rsplit('/', 1)[1] in ('.', '..')
            or type(number) is not int or number < 1
            or not isinstance(head, str) or not REF.fullmatch(head)):
        raise ExaminationError('Supply a repository, pull request number and full head identification.')


def api(path):
    token = os.environ.get('GH_TOKEN')
    if not token:
        raise ExaminationError('The GitHub read credential is absent.')
    connection = http.client.HTTPSConnection('api.github.com', timeout=12)
    try:
        connection.request('GET', path, headers={
            'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
            'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'baker-street-examination',
        })
        response = connection.getresponse()
        if response.status != 200:
            raise ExaminationError('GitHub did not return the commissioned evidence.')
        payload = response.read(MAX_BYTES + 1)
        if len(payload) > MAX_BYTES:
            raise ExaminationError('The GitHub evidence exceeds its allowance.')
        return decode(payload)
    except (OSError, http.client.HTTPException) as error:
        raise ExaminationError('The GitHub evidence could not be received.') from error
    finally:
        connection.close()


def particulars(pull, repository, head):
    if pull['state'] != 'open' or pull['head']['sha'] != head:
        raise ExaminationError('The pull request is closed or its head has changed.')
    source = pull['head']['repo']
    return {
        'head': head, 'base': pull['base']['sha'], 'title': pull['title'],
        'body': pull['body'] or '', 'changed_files': pull['changed_files'],
        'fork': source is None or source['full_name'].casefold() != repository.casefold(),
    }


def verify_current(snapshot, fetch=api):
    """Renew the currentness receipt without expanding the examined evidence."""
    repository, number, head = (snapshot[key] for key in ('repository', 'number', 'head'))
    check_target(repository, number, head)
    try:
        live = particulars(fetch(f'/repos/{repository}/pulls/{number}'), repository, head)
    except (TypeError, AttributeError, KeyError) as error:
        raise ExaminationError('GitHub returned unexpected pull request particulars.') from error
    if any(live[key] != snapshot[key] for key in ('base', 'title', 'body')):
        raise ExaminationError('The pull request particulars changed after the examination.')


def capture(repository, number, head, fetch=api):
    check_target(repository, number, head)
    endpoint = f'/repos/{repository}/pulls/{number}'
    try:
        before = particulars(fetch(endpoint), repository, head)
        if not REF.fullmatch(before['base']) or type(before['changed_files']) is not int:
            raise ExaminationError('GitHub did not return an admissible base or file count.')
        files = []
        merge_base = None
        limit = ''
        if before['changed_files'] > MAX_FILES:
            limit = 'The change exceeds the file allowance.'
        else:
            try:
                comparison = fetch(f'/repos/{repository}/compare/{before["base"]}...{head}?per_page=1&page=1')
                if comparison['base_commit']['sha'] != before['base']:
                    raise ExaminationError('GitHub returned a comparison against another base.')
                origin = comparison['merge_base_commit']['sha']
                if not isinstance(origin, str) or not REF.fullmatch(origin):
                    raise ExaminationError('GitHub did not provide the exact diff merge base.')
                merge_base = origin
                incoming = comparison['files']
            except ExaminationError:
                limit = 'GitHub did not provide the changed-file evidence within the allowance.'
            else:
                files = [{key: entry[key] for key in FILE_FIELDS if key in entry}
                         for entry in incoming]
                if len(files) != before['changed_files']:
                    limit = 'GitHub returned an incomplete file list.'
        after = particulars(fetch(endpoint), repository, head)
    except (KeyError, AttributeError, TypeError) as error:
        raise ExaminationError('The GitHub evidence has unexpected particulars.') from error
    if before != after:
        raise ExaminationError('The pull request particulars changed during collection.')
    snapshot = dict(before, repository=repository, number=number, files=files,
                    merge_base=merge_base, limitation=limit)
    if len(json.dumps(snapshot, ensure_ascii=True).encode()) >= MAX_BYTES:
        snapshot.update(files=[], limitation='The changed-file evidence exceeds the sealed byte allowance.')
    if len(json.dumps(snapshot, ensure_ascii=True).encode()) >= MAX_BYTES:
        raise ExaminationError('The pull request description exceeds the sealed byte allowance.')
    return snapshot


def admit(snapshot, head):
    if not isinstance(snapshot, dict) or not {'repository', 'number', 'head', 'base',
                                            'merge_base', 'title', 'body', 'files'} <= set(snapshot):
        raise ExaminationError('The snapshot is missing required particulars.')
    check_target(snapshot['repository'], snapshot['number'], head)
    if snapshot['head'] != head:
        raise ExaminationError('The recorded head differs from the commissioned head.')
    if not isinstance(snapshot['base'], str) or not REF.fullmatch(snapshot['base']):
        raise ExaminationError('The snapshot has no full base identification.')
    if (not all(isinstance(snapshot[key], str) for key in ('title', 'body'))
            or type(snapshot.get('fork', False)) is not bool
            or not isinstance(snapshot.get('limitation', ''), str)):
        raise ExaminationError('The snapshot has invalid text or fork particulars.')
    merge_base = snapshot['merge_base']
    if merge_base is None:
        if not snapshot.get('limitation') or snapshot['files']:
            raise ExaminationError('A comparison without a merge base is incomplete.')
    elif not isinstance(merge_base, str) or not REF.fullmatch(merge_base):
        raise ExaminationError('The comparison has no full merge-base identification.')
    files = snapshot['files']
    if not isinstance(files, list) or len(files) > MAX_FILES:
        raise ExaminationError('The snapshot exceeds its file allowance.')
    for entry in files:
        if (not isinstance(entry, dict) or set(entry) - FILE_FIELDS
                or not all(isinstance(entry.get(key), str) for key in ('filename', 'status'))
                or not all(isinstance(entry.get(key, ''), str) for key in ('patch', 'previous_filename'))
                or type(entry.get('changes', 0)) is not int):
            raise ExaminationError('The snapshot contains invalid changed file evidence.')
    return snapshot


def limitation(snapshot):
    if snapshot.get('limitation'):
        return 'GitHub did not supply a complete diff within the allowance.'
    for entry in snapshot['files']:
        patch = entry.get('patch', '')
        if not patch and (entry.get('changes', 0) or entry['status'] != 'renamed'):
            return 'GitHub omitted a changed file patch.'
        if 'changes' in entry:
            changed = sum(row.startswith(('+', '-')) for row in patch.splitlines())
            if changed != entry['changes']:
                return 'GitHub supplied a truncated changed file patch.'
    return ''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--pr', type=int, required=True)
    parser.add_argument('--head', required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        snapshot = capture(args.repo, args.pr, args.head)
        args.out.write_text(json.dumps(snapshot), encoding='utf-8')
    except (OSError, ExaminationError) as error:
        print(f'Unable to seal the source. {error}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
