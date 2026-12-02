#!/usr/bin/env python3
"""File a Baker Street report: archive it on the pull request's evidence branch, then update its role's comment.

One command per report. The report and the role's evidence (probes, inputs, commands, outputs, tests) are
redacted, scanned, and committed to `baker-street/pr-<N>`, an orphan branch that is never merged and never
force-pushed. Then the role's comment on the pull request is created or edited in place: a TL;DR, the latest
report, links to the role's earlier reports, and a Changelog table with one row appended.

It fails closed: a credential pattern or an unredacted home path stops it before any commit, push or comment.
`gh` must be authenticated for the comment; set BAKER_STREET_GH to use another executable.
"""
import argparse
from dataclasses import asdict, replace
from datetime import datetime, timezone
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from urllib.parse import quote, unquote, urlsplit

if __package__:
    from . import case_comment, formal_review
else:
    import case_comment
    import formal_review

COMMENT_LIMIT = 65536
COMMENT_ROLES = ('holmes', 'watson', 'moriarty', 'report')
ARCHIVE_ROLES = ('checker', 'blind_pass', 'case')
TITLES = {'holmes': 'Holmes', 'watson': 'Watson', 'moriarty': 'Moriarty', 'report': 'report'}
EXCLUDES = ('.git', 'node_modules', 'copy', 'base-copy', 'tree-*', 'subject')
LABEL = re.compile(r'(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9 ._-]*')
FULL_ID = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')
CHANGELOG_HEADER = '| Timestamp | HEAD SHA | What changed? | Who did it? | Why? |'
CHANGELOG_MARK = '<!-- baker-street:changelog -->'
INDEX_SIGNATURE = 'Written by `scripts/file_report.py`.'
SECTIONS_START = '<!-- baker-street:sections -->'
SECTIONS_END = '<!-- baker-street:sections-end -->'
CREDENTIALS = [
    ('GitHub token', re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})')),
    ('AWS access key', re.compile(r'\bAKIA[0-9A-Z]{16}\b')),
    ('private key', re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----')),
    ('GitLab token', re.compile(r'\bglpat-[A-Za-z0-9_-]{20,}')),
    ('npm token', re.compile(r'\bnpm_[A-Za-z0-9]{36}\b')),
    ('Google API key', re.compile(r'\bAIza[0-9A-Za-z_-]{35}\b')),
    ('Slack token', re.compile(r'\bxox[abprs]-[A-Za-z0-9-]{10,}')),
    ('API key', re.compile(r'\bsk-[A-Za-z0-9_-]{20,}')),
]
PRIVATE_PATHS = [
    ('home path', re.compile(r'/(?:Users|home)/[^/\s`\'"]+', re.IGNORECASE)),
    ('home path', re.compile(r'%2F(?:Users|home)%2F[^%\s`\'"]+', re.IGNORECASE)),
    ('home path', re.compile(r'\\/(?:Users|home)\\/[^/\\\s`\'"]+')),
    ('home path', re.compile(r'(?<![\w.~-])/root(?=/|$|[^\w.-])')),
    ('home path', re.compile(r'\b[A-Za-z]:\\{1,2}Users\\{1,2}[^\\\s`\'"]+')),
    ('home path', re.compile(r'-(?:Users|home)-[A-Za-z0-9._]+-')),
]
# Not inside a URL or a longer path such as ~/tmp: only an absolute temporary path is machine-specific.
TEMP = re.compile(r'(?<![\w.~:/-])(?:/private)?/(?:tmp|var/folders)/[^\s`\'")\]]*')


class Refused(Exception):
    """A check failed; nothing was written."""


def redact_counted(text, home):
    """Machine paths become `~` and `$TMPDIR/…`; returns the text and how many paths were replaced."""
    home = (home or '').rstrip('/')
    n = 0
    if home:
        text, n = re.subn(re.escape(home) + r'(?![\w.-]*[\w-])', '~', text)
    text, m = TEMP.subn('$TMPDIR/…', text)
    return text, n + m


def redact(text, home):
    return redact_counted(text, home)[0]


def masked(message):
    """A message with every recognized credential replaced, so a refusal never repeats the secret it refused."""
    text = str(message)
    for kind, pattern in CREDENTIALS:
        text = pattern.sub('<%s>' % kind, text)
    return text


def say(*parts, **kwargs):
    """print(), with every recognized credential masked: no stream the filer writes repeats a secret."""
    print(*(masked(p) for p in parts), **kwargs)


class Parser(argparse.ArgumentParser):
    """An argument parser whose errors are masked, since a mistyped value may be a secret."""

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(2, '%s: error: %s\n' % (self.prog, masked(message)))


def scan(text):
    """Every credential pattern or unredacted home path in the text, as (kind, excerpt)."""
    found = []
    for kind, pattern in CREDENTIALS:
        found += [('credential: ' + kind, 'at character %d' % m.start()) for m in pattern.finditer(text)]
    for kind, pattern in PRIVATE_PATHS:
        found += [(kind, m.group(0)) for m in pattern.finditer(text)]
    return found


def archive_path(round_, role, label=None):
    return 'round-%d/%s%s.md' % (round_, role, '-' + label if label else '')


def marker(role, pr):
    return '<!-- baker-street:role=%s pr=%d -->' % (role, pr)


def parse_changelog(body):
    """The managed Changelog table's rows, oldest first, as tuples of cells.

    The managed table is the one after the last CHANGELOG_MARK (a quoted marker is defused, so it cannot be taken for
    it), and only the rows beneath its own header are read. A body without the marker has no managed rows.
    """
    if CHANGELOG_MARK not in body:
        return []
    lines = [line.strip() for line in body.rsplit(CHANGELOG_MARK, 1)[1].splitlines()]
    if CHANGELOG_HEADER not in lines:
        # The section is there but its header was edited: rebuilding would silently drop every earlier row.
        raise RuntimeError('the comment\'s Changelog header has been altered by hand; restore the line %s before '
                           'filing, or its earlier rows would be dropped' % CHANGELOG_HEADER)
    rows = []
    for line in lines[lines.index(CHANGELOG_HEADER) + 1:]:
        if not line or re.fullmatch(r'<!-- baker-street:filing:[0-9a-f]{64} -->', line):
            continue
        if line == '</details>' and case_comment.INTRO_START in body:
            continue
        if set(line) <= set('|- '):
            continue
        cells = tuple(cell.strip() for cell in re.split(r'(?<!\\)\|', line.strip('|')))
        if not line.startswith('|') or not line.endswith('|') or len(cells) != 5:
            raise RuntimeError('the comment\'s Changelog contains an uncertain row; restore the original rows '
                               'from the comment\'s edit history before filing')
        rows.append(cells)
    return rows


def earlier_sections(body):
    """The report comment's dated sections, exactly as written. Refuses a comment whose markers were removed,
    since rebuilding it would drop sections that must stay as written."""
    if SECTIONS_START not in body or SECTIONS_END not in body:
        raise RuntimeError('the report comment has lost its section markers (%s, %s); restore them by hand before '
                           'filing, or its earlier sections would be dropped' % (SECTIONS_START, SECTIONS_END))
    return body.split(SECTIONS_START, 1)[1].rsplit(SECTIONS_END, 1)[0].strip('\n')


def defuse(text):
    """Supplied text with any Baker Street marker made inert, so a quotation cannot pass for the filer's own."""
    return str(text).replace('<!-- baker-street:', '<!-- baker-street (quoted):')


def cell(text):
    """A Changelog cell: one line, with its pipes escaped so the table keeps five columns."""
    return re.sub(r'(?<!\\)\|', r'\\|', ' '.join(defuse(text).split()))


def render_changelog(rows, row, *, collapsed=False):
    table = '\n'.join([CHANGELOG_HEADER, '| --- | --- | --- | --- | --- |']
                      + ['| %s |' % ' | '.join(r) for r in [*rows, tuple(map(cell, row))]])
    if collapsed:
        return f'{CHANGELOG_MARK}\n<details>\n<summary>Changelog</summary>\n\n{table}\n\n</details>\n'
    return f'{CHANGELOG_MARK}\n## Changelog\n\n{table}'


def fits(body):
    """Within GitHub's comment limit, counted in UTF-8 bytes: never fewer than characters, so either reading holds."""
    return len(body.encode('utf-8')) < COMMENT_LIMIT


def render_comment(role, repo, pr, tldr, report, report_url, earlier, rows, row, sections=None, heading=None, suffix=''):
    """The role's comment: a TL;DR, the latest report (inline when it fits), links to the other reports, and the
    Changelog. For the report role, `sections` holds the earlier dated sections, kept as written; a new section
    carrying this filing's TL;DR and a link to its report is appended below them."""
    title = 'Baker Street: ' + TITLES.get(role, role)
    tldr, report = defuse(tldr), defuse(report)
    links = '\n'.join('- [%s](%s)' % pair for pair in earlier) or '- none'
    changelog = render_changelog(rows, row)
    kept = []
    if sections is not None:
        dated = '#### %s\n\n**TL;DR.** %s\n\n[The report](%s), on the evidence branch.' % (
            heading or 'Filed %s' % row[0], tldr, report_url)
        kept = ['### Each round', '', SECTIONS_START, '\n\n'.join(filter(None, [sections, dated])), SECTIONS_END, '']

    def body(inline):
        return '\n'.join([
            marker(role, pr), '## ' + title, '', '**TL;DR.** ' + tldr, '',
            '**Latest report:** [the full report](%s), on the evidence branch. %s' % (
                report_url, 'Other reports:' if sections is not None else 'Earlier reports:'),
            links, '', inline, ''] + kept + [changelog, '']) + suffix

    full = body('<details><summary>Latest report</summary>\n\n%s\n\n</details>' % report)
    if fits(full):
        return full
    short = body('The latest report is too long for a comment; read [the full report](%s).' % report_url)
    if fits(short):
        return short
    raise RuntimeError('the %s comment would pass GitHub\'s %d-character limit even without the latest report; '
                       'its earlier sections are kept as written, so nothing was filed' % (role, COMMENT_LIMIT))


def gh(*args):
    exe = os.environ.get('BAKER_STREET_GH', 'gh')
    done = subprocess.run([exe, *args], capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError('gh %s failed: %s' % (' '.join(args[:3]), done.stderr.strip()))
    return done.stdout


def json_values(text):
    """Every JSON value in text: `gh api --paginate` prints one array per page."""
    decoder, values, i = json.JSONDecoder(), [], 0
    while True:
        while i < len(text) and text[i].isspace():
            i += 1
        if i >= len(text):
            return values
        value, i = decoder.raw_decode(text, i)
        values.append(value)


def git(cwd, *args):
    done = subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError('git %s failed: %s' % (' '.join(args[:2]), done.stderr.strip()))
    return done.stdout


def pull_metadata(args):
    endpoint = f'repos/{args.repo}/pulls/{args.pr}'
    pull = json.loads(gh('api', endpoint))
    if pull['head']['sha'] != args.head:
        raise ValueError('The pull request head changed. Examine the new head before filing.')
    return pull


def git_commit_rows(args, base):
    if not FULL_ID.fullmatch(base):
        raise ValueError('The pull request base is not a full Git object ID.')
    with tempfile.TemporaryDirectory() as tmp:
        git(tmp, 'init', '-q')
        git(tmp, 'fetch', '-q', '--no-tags', '--', args.remote,
            f'refs/pull/{args.pr}/head:refs/review/head', base)
        if git(tmp, 'rev-parse', 'refs/review/head').strip() != args.head:
            raise ValueError('The fetched pull request head changed.')
        lines = git(tmp, 'log', '--reverse', '--topo-order', '--format=%H%x00%cI%x00%s',
                    f'{base}..{args.head}').splitlines()
    return [line.split('\x00', 2) for line in lines]


def case_context(args):
    """Read the submitter and the complete commit range at the reviewed head."""
    pull = pull_metadata(args)
    endpoint = f'repos/{args.repo}/pulls/{args.pr}/commits?per_page=100'
    commits = [commit for page in json_values(gh('api', '--paginate', endpoint)) for commit in page]
    if len(commits) == pull['commits']:
        rows = [(entry['sha'], entry['commit']['committer']['date'], entry['commit']['message'].partition('\n')[0])
                for entry in commits]
    else:
        rows = git_commit_rows(args, pull['base']['sha'])
    current = pull_metadata(args)
    if any(current.get(field) != pull.get(field) for field in ('base', 'body', 'commits', 'title', 'user')):
        raise ValueError('The pull request changed while its commit timeline was read.')
    hashes = {row[0] for row in rows}
    if len(rows) != pull['commits'] or len(hashes) != len(rows) or args.head not in hashes:
        raise ValueError('The pull request commit timeline is incomplete.')
    if not all(FULL_ID.fullmatch(sha) for sha in hashes):
        raise ValueError('The pull request commit timeline contains an invalid object ID.')
    login = pull['user']['login']
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]*(?:\[bot\])?', login):
        raise ValueError('The pull request submitter has no usable GitHub handle.')
    info = login, case_text(' '.join(pull['title'].split()), 'pull request title')
    return info, [(sha, case_comment.utc(stamp), case_text(subject, 'commit subject'))
                  for sha, stamp, subject in rows]


def pull_pages(endpoint):
    return [item for page in json_values(gh('api', '--paginate', endpoint)) for item in page]


def check_formal_basis(args):
    formal_review.check_basis(pull_metadata(args), args.formal_record[0])


def check_formal_review(args):
    endpoint = f'repos/{args.repo}/pulls/{args.pr}'
    check_formal_basis(args)
    _, _, findings = args.formal_record
    if findings:
        args.formal_positions = formal_review.check_anchors(findings, pull_pages(endpoint + '/files?per_page=100'))
    check_formal_basis(args)


def existing_formal_review(args, case_url):
    route = f'repos/{args.repo}/pulls/{args.pr}/reviews'
    actor = json.loads(gh('api', 'user'))['login']
    payload, marker = formal_review.payload(args, case_url)
    _, state = formal_review.EVENTS[args.case_prose.verdict]
    return formal_review.matching_review(pull_pages(route + '?per_page=100'), actor, marker, payload, state)


def check_case_round(args, body):
    entries = formal_review_case_rounds(body)
    if not entries or entries[-1][0] != args.round:
        raise RuntimeError('The formal review was superseded by a later case examination.')
    verdict = args.case_prose.verdict
    current_section = body.partition(case_comment.UPDATES_END)[2].lstrip('\n')
    if (entries[-1][1:3] != (verdict, args.head[:8])
            or not current_section.startswith(f'## Verdict · `{verdict}`\n')):
        raise RuntimeError('The current case verdict or head no longer matches this formal review.')


def formal_review_case_rounds(body):
    try:
        return case_comment.review_entries(parse_changelog(body))
    except ValueError as error:
        raise RuntimeError('The case comment has an invalid examination history.') from error


def check_published_case_round(args, actor, case_url):
    endpoint = f'repos/{args.repo}/issues/{args.pr}/comments'
    cases = [entry for entry in pull_pages(endpoint) if entry.get('html_url') == case_url
             and entry.get('user', {}).get('login') == actor
             and marker('report', args.pr) in (entry.get('body') or '')]
    if len(cases) != 1:
        raise RuntimeError('The current case comment could not be confirmed before submitting the formal review.')
    check_case_round(args, cases[0]['body'])


def submit_formal_review(args, case_url):
    check_formal_basis(args)
    route = f'repos/{args.repo}/pulls/{args.pr}/reviews'
    actor = json.loads(gh('api', 'user'))['login']
    payload, marker = formal_review.payload(args, case_url)
    _, state = formal_review.EVENTS[args.case_prose.verdict]
    review = existing_formal_review(args, case_url)
    if review is None:
        check_published_case_round(args, actor, case_url)
        check_formal_basis(args)
        with tempfile.NamedTemporaryFile('w', suffix='.json') as stream:
            json.dump(payload, stream)
            stream.flush()
            try:
                review = json.loads(gh('api', '-X', 'POST', route, '--input', stream.name))
            except RuntimeError:
                review = existing_formal_review(args, case_url)
                if review is None:
                    raise
        if formal_review.matching_review([review], actor, marker, payload, state) is None:
            raise RuntimeError('GitHub did not confirm the submitted formal review.')
    if payload['comments']:
        comments = pull_pages(route + f'/{review["id"]}/comments?per_page=100')
        formal_review.check_published_comments(comments, payload['comments'], args.head, args.formal_positions)
    return review['html_url']


def regular(path):
    """True for a regular file, judged without following a link or opening it."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return True   # an unreadable entry is refused, with its reason, where it is read


def collect(report, evidence, role, round_, label, home, excludes, max_bytes, archive_base=None):
    """The files to archive, redacted and scanned: {archive path: bytes}, and the files left out."""
    files, skipped, problems, redactions = {}, [], [], {}
    sources = {}
    evidence_prefix = 'round-%d/evidence/%s%s/' % (round_, role, '-' + label if label else '')
    local_prefixes = sorted({str(Path(evidence).absolute()) + '/', str(Path(evidence).resolve()) + '/'},
                            key=len, reverse=True) if evidence else []

    def add(dst, src):
        problems.extend((dst, k, e) for k, e in scan(dst))
        try:
            raw = src.read_bytes()
        except OSError as error:
            raise Refused('refusing to archive: %s cannot be read (%s)' % (dst, error.strerror or error))
        try:
            text = raw.decode('utf-8')
        except UnicodeDecodeError:
            text = None
        if text is None or '\0' in text:
            # Compressed, binary or UTF-16 bytes hide their text from the scan: refuse rather than guess.
            problems.append((dst, 'not UTF-8 text', 'cannot be examined for credentials or private paths'))
            return
        sources[dst] = src
        files[dst] = raw

    for given, what in ((report, 'report'), (evidence, 'evidence directory')):
        if given and Path(given).is_symlink():
            raise Refused('refusing to archive: the %s %s is a symlink; name the file itself' % (what, Path(given).name))
    if Path(report).exists() and not regular(Path(report)):
        raise Refused('refusing to archive: the report %s is not a regular file' % Path(report).name)
    try:
        Path(report).read_bytes().decode('utf-8')
    except OSError as e:
        raise Refused('refusing to archive: the report %s cannot be read (%s)' % (Path(report).name, e.strerror or e))
    except UnicodeDecodeError as e:
        raise Refused('refusing to archive: the report %s is not UTF-8 text (%s)' % (Path(report).name, e))
    add(archive_path(round_, role, label), report)
    if evidence:
        root = Path(evidence)
        if not root.is_dir():
            raise Refused('refusing to archive: the evidence %s is not a directory' % root.name)

        def unreadable(error):
            raise Refused('refusing to archive: the evidence under %s cannot be read (%s)'
                          % (root.name, error.strerror or error))

        for dirpath, dirnames, filenames in os.walk(root, onerror=unreadable):
            dirnames[:] = sorted(d for d in dirnames if not any(fnmatch.fnmatch(d, p) for p in excludes))
            filenames = [n for n in filenames if not any(fnmatch.fnmatch(n, p) for p in excludes)]
            for name in dirnames + filenames:
                if (Path(dirpath) / name).is_symlink():
                    # A link may lead anywhere on the machine; its target was never chosen as evidence.
                    raise Refused('refusing to archive: the evidence contains a symlink, %s'
                                  % (Path(dirpath) / name).relative_to(root).as_posix())
            for name in sorted(filenames):
                if any(fnmatch.fnmatch(name, p) for p in excludes):
                    continue
                src = Path(dirpath) / name
                if not regular(src):
                    # A FIFO, socket or device can block a read for ever, or yield what was never saved as evidence.
                    raise Refused('refusing to archive: the evidence %s is not a regular file; leave it out with '
                                  '--exclude' % src.relative_to(root).as_posix())
                rel = src.relative_to(root).as_posix()
                if src.resolve() == Path(report).resolve():
                    continue
                try:
                    size = src.stat().st_size
                except OSError as error:
                    raise Refused('refusing to archive: %s cannot be read (%s)' % (rel, error.strerror or error))
                if size > max_bytes:
                    skipped.append(rel)
                    continue
                add('round-%d/evidence/%s%s/%s' % (round_, role, '-' + label if label else '', rel), src)
    destinations = {}
    if archive_base:
        for dst, src in sources.items():
            if dst.startswith(evidence_prefix):
                for path in (src.absolute(), src.resolve()):
                    destinations[str(path)] = archive_base + quote(dst)
    for dst, raw in files.items():
        text, projected = raw.decode('utf-8'), 0

        def project_link(match):
            nonlocal projected
            target = match.group(2)
            angled = target.startswith('<') and target.endswith('>')
            spelling = target[1:-1] if angled else target
            try:
                parts = urlsplit(spelling)
            except ValueError:
                return match.group(0)
            if parts.scheme or parts.netloc or not parts.path:
                return match.group(0)

            def lookup(path):
                return destinations.get(path) or destinations.get(
                    os.path.abspath(sources[dst].parent / path))

            destination = lookup(unquote(spelling))
            if destination is None:
                destination = lookup(unquote(parts.path))
                if destination is not None:
                    destination += ('?' + parts.query if parts.query else '')
                    destination += ('#' + parts.fragment if parts.fragment else '')
            if destination is None:
                return match.group(0)
            projected += 1
            return match.group(1) + ('<' + destination + '>' if angled else destination)

        # Decode only Markdown destinations for lookup; never reinterpret the exhibit's other text.
        text = re.sub(r'(\]\([ \t]*|^[ \t]{0,3}\[[^\]\n]+\]:[ \t]*)(<[^>\n]+>|[^\s)]+)',
                      project_link, text, flags=re.MULTILINE)
        for path in sorted(destinations, key=len, reverse=True):
            projected += text.count(path)
            text = text.replace(path, destinations[path])
        for prefix in local_prefixes:
            projected += text.count(prefix)
            text = text.replace(prefix, evidence_prefix)
        text, count = redact_counted(text, home)
        count += projected
        if count:
            redactions[dst] = count
        problems.extend((dst, k, e) for k, e in scan(text))
        files[dst] = text.encode('utf-8')
    if skipped:
        omissions = archive_path(round_, role, label).removesuffix('.md') + '.omissions.json'
        names = [masked(redact(name, home)) for name in skipped]
        record = json.dumps({'max_file_bytes': max_bytes, 'omitted': names}, indent=2) + '\n'
        problems.extend((omissions, kind, evidence) for kind, evidence in scan(record))
        files[omissions] = record.encode('utf-8')
    if problems:
        lines = ['%s: %s (%s)' % p for p in problems]
        raise Refused('refusing to archive: a credential or private path was found\n' + '\n'.join(lines))
    return files, skipped, redactions


def render_index(repo, pr, paths):
    rounds = {}
    for p in sorted(paths):
        head, _, rest = p.partition('/')
        if head.startswith('round-') and '/' not in rest:
            rounds.setdefault(int(head[6:]), []).append(p)
    lines = ['# Baker Street review of %s#%d' % (repo, pr), '',
             'Every report of the review, and the investigators\' evidence under each round\'s `evidence/`. This orphan',
             'branch shares no history with the default branch and is never merged. Written by `scripts/file_report.py`.',
             '', '| Round | Reports |', '| --- | --- |']
    for r in sorted(rounds):
        lines.append('| %d | %s |' % (r, ', '.join('[%s](%s)' % (Path(p).stem, quote(p)) for p in rounds[r])))
    return '\n'.join(lines) + '\n'


def commit_message(args, files):
    return '\n'.join(
        ['Baker Street round %d: %s report for %s#%d' % (args.round, args.role, args.repo, args.pr), '',
         'Reviewed head %s.' % args.head, 'Files:'] + ['- ' + p for p in sorted(files)]
        + (['', 'Redacted:'] + ['- %s: %d machine path%s' % (p, n, '' if n == 1 else 's')
                               for p, n in sorted(getattr(args, 'redactions', {}).items())]
           if getattr(args, 'redactions', None) else [])
        + ([''] + args.trailer if args.trailer else []))


def branch_listing(remote, branch):
    """The evidence branch's file names, or [] when the branch does not exist yet."""
    with tempfile.TemporaryDirectory() as tmp:
        git(tmp, 'init', '-q')
        if not git(tmp, 'ls-remote', '--heads', remote, branch).strip():
            return []
        git(tmp, 'fetch', '-q', remote, 'refs/heads/%s' % branch)
        return [p for p in git(tmp, 'ls-tree', '-r', '-z', '--name-only', 'FETCH_HEAD').split('\0') if p]


def archive(args, files, branch):
    """Commit the files to the evidence branch and push without force. Returns the commit ID."""
    with tempfile.TemporaryDirectory() as tmp:
        git(tmp, 'init', '-q')
        # Evidence is stored byte for byte: no line-ending conversion, filters or attributes from the user or the evidence.
        git(tmp, 'config', 'core.autocrlf', 'false')
        git(tmp, 'config', 'core.safecrlf', 'false')
        (Path(tmp) / '.git' / 'info').mkdir(parents=True, exist_ok=True)
        (Path(tmp) / '.git' / 'info' / 'attributes').write_text('* -text -filter -ident -working-tree-encoding\n')
        git(tmp, 'remote', 'add', 'origin', args.remote)
        for attempt in (1, 2):
            exists = git(tmp, 'ls-remote', '--heads', 'origin', branch).strip()
            if exists:
                git(tmp, 'fetch', '-q', 'origin', 'refs/heads/%s' % branch)
                git(tmp, 'checkout', '-q', '-B', branch, 'FETCH_HEAD')
                links = [line.split('\t', 1)[1] for line in git(tmp, 'ls-files', '-s', '-z').split('\0')
                         if line.startswith('120000 ')]
                if links:
                    # A link on the branch could carry a write outside this checkout.
                    raise RuntimeError('%s contains a symlink (%s); nothing was filed. Remove it from the branch first'
                                       % (branch, ', '.join(links)))
                index = Path(tmp) / 'README.md'
                if not index.is_file() or INDEX_SIGNATURE not in index.read_text(encoding='utf-8', errors='replace'):
                    # Someone else's branch of that name: replacing its README would misdescribe it.
                    raise RuntimeError('%s exists but was not written by scripts/file_report.py; nothing was filed. '
                                       'Rename or remove that branch, or ask its owner' % branch)
            else:
                git(tmp, 'checkout', '-q', '--orphan', branch)
            for path, data in files.items():
                target = Path(tmp) / path
                if target.exists() and target.read_bytes() != data:
                    # A filed report is testimony: a different account goes under a new --label, never over it.
                    raise RuntimeError('%s is already filed on %s with different contents; file the new account '
                                       'under its own --label (for example first, repairs)' % (path, branch))
            if args.dry_run:
                return git(tmp, "rev-parse", "HEAD").strip() if exists else ""
            for path, data in files.items():
                target = Path(tmp) / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            tracked = [p for p in git(tmp, 'ls-files', '-z').split('\0') if p] if exists else []
            (Path(tmp) / 'README.md').write_text(render_index(args.repo, args.pr, set(tracked) | set(files)))
            # Every collected file is staged, whatever ignore rules the evidence or the user's config carry.
            git(tmp, '-c', 'core.excludesFile=', 'add', '-A', '--force')
            if not git(tmp, 'status', '--porcelain').strip():
                return git(tmp, 'rev-parse', 'HEAD').strip()
            git(tmp, 'commit', '-q', '-m', commit_message(args, files))
            push = subprocess.run(['git', 'push', '-q', 'origin', 'HEAD:refs/heads/%s' % branch],
                                  cwd=tmp, capture_output=True, text=True)
            if push.returncode == 0:
                return git(tmp, 'rev-parse', 'HEAD').strip()
            if attempt == 2:
                raise RuntimeError('push to %s was rejected twice: %s' % (branch, push.stderr.strip()))
            git(tmp, 'checkout', '-q', '--detach')
            subprocess.run(['git', 'branch', '-D', branch], cwd=tmp, capture_output=True)
    raise AssertionError('unreachable')


def build_comment(args, branch, files):
    """The existing comment for this role, or None, and the body it should have after this filing."""
    base = 'https://github.com/%s/blob/%s/' % (args.repo, branch)
    current = archive_path(args.round, args.role, args.label)
    existing = None
    # Only a comment written by the filing account is ours: anyone may paste the marker into a comment.
    login = json.loads(gh('api', 'user')).get('login')
    foreign = []
    for page in json_values(gh('api', '--paginate', 'repos/%s/issues/%d/comments' % (args.repo, args.pr))):
        for comment in page if isinstance(page, list) else [page]:
            if marker(args.role, args.pr) not in comment.get('body', ''):   # anywhere: a hand edit may precede it
                continue
            author = (comment.get('user') or {}).get('login')
            if author == login:
                existing = comment
            else:
                foreign.append('%s (%s)' % (comment.get('html_url', comment.get('id')), author))
    if foreign:
        # Posting beside it would leave two role comments; editing it would trust another hand. Ask a maintainer.
        raise RuntimeError('another account\'s comment carries the %s marker: %s; nothing was filed. Have a maintainer '
                           'delete it or edit out its marker (a hidden comment is still listed), then file again' % (args.role, ', '.join(foreign)))
    if existing and CHANGELOG_MARK not in existing['body']:
        # Only the filer's own marker locates the Changelog; a heading or table quoted in a report cannot.
        raise RuntimeError('the existing %s comment has lost its Changelog marker (%s); restore the marker and the table '
                           'beneath it by hand before filing, or its earlier rows would be lost' % (args.role, CHANGELOG_MARK))
    prose = getattr(args, 'case_prose', None)
    if existing and case_comment.INTRO_START in existing['body'] and not prose:
        raise RuntimeError('This comment requires a --case-post record to preserve its history.')
    if prose:
        try:
            pull, commits = case_context(args)
            repair_commits = offered_commits(args, prose.repair)
        except (KeyError, TypeError, ValueError) as error:
            raise RuntimeError(f'Cannot seal the case timeline: {error}') from error
    prose_fields = asdict(prose) if prose else {}
    if prose_fields.get('repair') is None:
        prose_fields.pop('repair', None)
    identity = json.dumps([args.repo, args.pr, args.role, args.round, args.label, args.head,
                           args.tldr, args.who, args.why,
                           *([prose_fields] if prose else []),
                           sorted((name, hashlib.sha256(data).hexdigest()) for name, data in files.items())],
                          ensure_ascii=True, separators=(',', ':'))
    filing_mark = '<!-- baker-street:filing:%s -->' % hashlib.sha256(identity.encode('utf-8')).hexdigest()
    past_marks = re.findall(r'^<!-- baker-street:filing:[0-9a-f]{64} -->$',
                           existing['body'] if existing else '', re.MULTILINE)
    if filing_mark in past_marks:
        return existing, existing['body']
    roles = (args.role,)
    if args.role == 'report':
        roles = (COMMENT_ROLES if prose else roles) + ARCHIVE_ROLES
    pattern = re.compile(r'^round-(\d+)/(?:%s)(?:-[^/]*)?\.md$' % '|'.join(map(re.escape, roles)))
    earlier = sorted({p for p in args.branch_files if pattern.search(p) and p != current},
                     key=lambda p: (int(pattern.search(p).group(1)), p))
    if prose:
        return existing, build_public_case(args, prose, pull, commits, existing, files[current],
                                           base, current, earlier, [*past_marks, filing_mark], repair_commits)
    row = (datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC'), args.head[:7],
           'Round %d %s report filed%s' % (args.round, args.role, ' (%s)' % args.label if args.label else ''),
           args.who, args.why)
    body = render_comment(args.role, args.repo, args.pr, args.tldr, files[current].decode('utf-8'), base + quote(current),
                          [(p.split('/')[0].replace('-', ' ').capitalize() + ': ' + Path(p).stem, base + quote(p)) for p in earlier],
                          parse_changelog(existing['body']) if existing else [], row,
                          sections=(earlier_sections(existing['body']) if existing else '') if args.role == 'report' else None,
                          heading='Round %d%s, filed %s for `%s`' % (args.round, ' (%s)' % args.label if args.label else '',
                                                                   row[0], args.head[:7]),
                          suffix='\n' + '\n'.join(past_marks + [filing_mark]) + '\n')
    return existing, body


def offered_commits(args, offer):
    """Verify the advertised upstream tip and return the ordered, linear repair commits."""
    if offer is None:
        return ()
    endpoint = f'repos/{args.repo}'
    try:
        branch = quote(offer.branch, safe='/')
        ref = json.loads(gh('api', f'{endpoint}/git/ref/heads/{branch}'))['object']
        if ref['sha'] != offer.head or ref['type'] != 'commit':
            raise ValueError('The repair branch no longer points to the checked commit.')
        comparison = json.loads(gh('api', f'{endpoint}/compare/{args.head}...{offer.head}'))
        commits = comparison['commits']
        if (comparison['status'] != 'ahead' or comparison['merge_base_commit']['sha'] != args.head
                or not commits or comparison['ahead_by'] != len(commits)):
            raise ValueError('The repair branch does not contain a complete repair based on the reviewed head.')
        parent, result = args.head, []
        for commit in commits:
            sha = commit['sha']
            if not FULL_ID.fullmatch(sha) or [entry['sha'] for entry in commit['parents']] != [parent]:
                raise ValueError('The repair branch must contain a linear sequence of checked commits.')
            result.append(sha)
            parent = sha
        if parent != offer.head:
            raise ValueError('The repair branch comparison did not reach the checked tip.')
        return tuple(result)
    except (KeyError, TypeError, ValueError) as error:
        raise RuntimeError(f'Cannot verify the offered repair branch: {error}') from error


def build_public_case(args, prose, pull, commits, existing, report, base, current, earlier, marks, repair_commits):
    body = existing['body'] if existing else ''
    rows = parse_changelog(body)
    old_sections = earlier_sections(body) if body and case_comment.INTRO_START not in body else ''
    row = (datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC'), args.head[:8],
           f'Review {args.round} — {prose.verdict}' + (f'. {args.tldr}' if args.tldr else ''),
           args.who, args.why)
    changelog = render_changelog(rows, row, collapsed=True)
    links = [(f'Round {path.split("/")[0].removeprefix("round-")} · {Path(path).stem}', base + quote(path))
             for path in earlier]
    try:
        result = case_comment.render_case(
            prose, repo=args.repo, pr=args.pr, pull=pull, commits=commits, marker=marker(args.role, args.pr),
            row=tuple(map(cell, row)), rows=rows, old_body=body, old_sections=old_sections,
            report=defuse(report.decode('utf-8')), report_url=base + quote(current), earlier=links,
            changelog=changelog, suffix='\n' + '\n'.join(marks) + '\n',
            cherry_pick=repair_commits,
        )
    except ValueError as error:
        raise RuntimeError(str(error)) from error
    if not fits(result):
        raise RuntimeError('The case exceeds GitHub’s comment limit. Shorten the current report and keep the evidence in the archive.')
    return result


def post_comment(args, branch, files, existing, body):
    """Create the comment, or edit it; if another filing changed it after it was read, rebuild from the fresh copy
    so that filing's sections and Changelog rows are kept. (A change in the moment between this read and the edit
    can still be lost; GitHub offers no conditional edit.)"""
    if existing:
        fresh = json.loads(gh('api', 'repos/%s/issues/comments/%d' % (args.repo, existing['id'])))
        stale = fresh.get('body') != existing.get('body')
    else:
        stale = True   # another filing may have created the comment since it was looked for
    if stale:
        args.branch_files = sorted(set(branch_listing(args.remote, branch)) | set(files))
        existing, body = build_comment(args, branch, files)
    if getattr(args, 'case_prose', None):
        try:
            pull_metadata(args)
            offered_commits(args, args.case_prose.repair)
        except (KeyError, TypeError, ValueError) as error:
            raise RuntimeError(f'Cannot confirm the case head: {error}') from error
    if getattr(args, 'formal_record', None):
        check_formal_basis(args)
    if existing and body == existing['body']:
        return existing['html_url']
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as f:
        json.dump({'body': body}, f)
    try:
        if existing:
            out = gh('api', '-X', 'PATCH', 'repos/%s/issues/comments/%d' % (args.repo, existing['id']), '--input', f.name)
        else:
            out = gh('api', '-X', 'POST', 'repos/%s/issues/%d/comments' % (args.repo, args.pr), '--input', f.name)
    finally:
        os.unlink(f.name)
    return json.loads(out).get('html_url', '')


def parse(argv):
    p = Parser(description=__doc__.split('\n\n')[0])
    p.add_argument('--repo', required=True, help='owner/name of the pull request\'s repository')
    p.add_argument('--pr', required=True, type=int)
    p.add_argument('--role', required=True, choices=COMMENT_ROLES + ARCHIVE_ROLES)
    p.add_argument('--round', required=True, type=int)
    p.add_argument('--head', required=True, help='full commit ID the report reviewed')
    p.add_argument('--report', required=True, help='the report file')
    p.add_argument('--archive-only', action='store_true', help='file an investigator’s paper without a comment')
    p.add_argument('--formal-review', type=Path, help='formal review summary and inline findings JSON')
    p.add_argument('--case-post', type=Path, help='case prose JSON for the public report comment')
    p.add_argument('--label', help='distinguishes two reports of one role in one round, e.g. first, repairs')
    p.add_argument('--evidence', help='directory of the role\'s evidence: probes, inputs, commands, outputs, tests')
    p.add_argument('--exclude', action='append', default=list(EXCLUDES), help='directory or file name pattern to leave out')
    p.add_argument('--max-file-bytes', type=int, default=2_000_000)
    p.add_argument('--tldr', help='the comment\'s TL;DR; required for a role with a comment')
    p.add_argument('--who', required=True, help='agent and model, or person, for the Changelog')
    p.add_argument('--why', required=True, help='reason for the Changelog')
    p.add_argument('--trailer', action='append', default=[], help='commit trailer, e.g. "Agent-Tool: Claude Code"')
    p.add_argument('--remote', help='push URL; default https://github.com/<repo>.git')
    p.add_argument('--dry-run', action='store_true', help='print what would be committed and posted; write nothing')
    args = p.parse_args(argv)
    if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+', args.repo)
            or args.repo.rsplit('/', 1)[-1] in ('.', '..')):
        p.error('--repo must name one repository as owner/name')
    if not FULL_ID.fullmatch(args.head):
        p.error('--head must be a full lowercase commit ID')
    if args.case_post and (args.role != 'report' or args.label):
        p.error('--case-post requires the unlabelled report role')
    if args.archive_only and args.role == 'report':
        p.error('--archive-only is for evidence and investigator papers')
    if args.formal_review and not args.case_post:
        p.error('--formal-review requires --case-post')
    if args.role in COMMENT_ROLES and not (args.archive_only or args.tldr or args.case_post):
        p.error('--tldr is required for role %s' % args.role)
    if args.label is not None and not LABEL.fullmatch(args.label):
        p.error('--label must be letters, digits, spaces, dots, dashes or underscores, start with a letter or digit, '
                'and contain no "/" or ".."')
    if args.round < 1 or args.pr < 1:
        p.error('--round and --pr must be positive')
    args.remote = args.remote or 'https://github.com/%s.git' % args.repo
    return args


def clean_metadata(args, home):
    """Redact the fields that reach the comment or the commit, and refuse any that still hold a finding."""
    problems = []
    for name in ('repo', 'tldr', 'who', 'why', 'label'):
        value = getattr(args, name)
        if value is not None:
            value = redact(value, home)
            setattr(args, name, value)
            found = scan(value)
            if name == 'repo':   # an owner/name, not a path: only a credential in it is a finding
                found = [(k, e) for k, e in found if k.startswith('credential')]
            problems += [('--' + name, k, e) for k, e in found]
    args.trailer = [redact(t, home) for t in args.trailer]
    for t in args.trailer:
        problems += [('--trailer', k, e) for k, e in scan(t)]
    if problems:
        lines = ['%s: %s (%s)' % p for p in problems]
        raise Refused('refusing to publish: a credential or private path was found\n' + '\n'.join(lines))


def case_text(text, field):
    clean = defuse(redact(text, os.environ.get('HOME', '')))
    if scan(clean):
        raise ValueError(f'The {field} contains a credential or private path.')
    return clean


def main(argv=None):
    args = parse(argv)
    branch = 'baker-street/pr-%d' % args.pr
    comments = args.role in COMMENT_ROLES and not args.archive_only
    try:
        clean_metadata(args, os.environ.get('HOME', ''))
        if args.case_post:
            prose = case_comment.read_prose(args.case_post)
            values = {name: case_text(value, name) if isinstance(value, str) else value
                      for name, value in vars(prose).items() if name != 'repair'}
            offer = prose.repair
            if offer:
                offer = replace(offer, checks=case_text(offer.checks, 'repair checks'))
            args.case_prose = replace(prose, repair=offer, **values)
        if args.formal_review:
            args.formal_record = formal_review.read_record(args.formal_review, case_text, case_comment.unique_fields)
            check_formal_review(args)
        files, skipped, args.redactions = collect(Path(args.report), args.evidence, args.role, args.round, args.label,
                                 os.environ.get('HOME', ''), args.exclude, args.max_file_bytes,
                                 'https://github.com/%s/blob/%s/' % (args.repo, branch))
    except (KeyError, TypeError, OSError, Refused, RuntimeError, ValueError) as e:
        say('file_report: %s' % masked(e), file=sys.stderr)
        return 2
    if args.dry_run:
        try:
            archive(args, files, branch)
        except RuntimeError as error:
            say("file_report: cannot preview the archive: %s" % error, file=sys.stderr)
            return 2
        say('would commit to %s on %s:' % (branch, args.remote))
        for path in sorted(files):
            say('  ' + path)
        for rel in skipped:
            say('  left out (over --max-file-bytes): ' + rel)
        say('\ncommit message:\n' + commit_message(args, files))
        if not comments:
            say('\nwould not post a comment for the %s role on %s#%d' % (args.role, args.repo, args.pr))
            return 0
        try:
            args.branch_files = sorted(set(branch_listing(args.remote, branch)) | set(files))
            existing, body = build_comment(args, branch, files)
            if args.formal_review:
                check_case_round(args, body)
            formal_receipt = existing_formal_review(args, existing['html_url']) if args.formal_review and existing else None
        except (KeyError, TypeError, RuntimeError, ValueError) as e:
            say('file_report: cannot preview the comment: %s' % masked(e), file=sys.stderr)
            return 2
        say('\nwould %s the %s comment on %s#%d:\n%s' % ('update' if existing else 'post', args.role,
                                                          args.repo, args.pr, body))
        if formal_receipt:
            say('would reuse formal review: ' + formal_receipt['html_url'])
        elif args.formal_review:
            case_url = existing['html_url'] if existing else '(case comment URL after filing)'
            payload, _ = formal_review.payload(args, case_url)
            say('\nwould submit formal review:\n' + json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    try:
        if comments:
            # Build the comment before anything is pushed, so a comment that cannot be written stops the filing.
            args.branch_files = sorted(set(branch_listing(args.remote, branch)) | set(files))
            existing, body = build_comment(args, branch, files)
        if args.formal_review:
            check_case_round(args, body)
            check_formal_basis(args)
            if existing:
                existing_formal_review(args, existing['html_url'])
        commit = archive(args, files, branch)
        say('archived %d file(s) on %s at %s' % (len(files), branch, commit[:7]))
        for rel in skipped:
            say('left out (over --max-file-bytes): ' + rel)
        if comments:
            if args.formal_review:
                check_formal_basis(args)
            case_url = post_comment(args, branch, files, existing, body)
            say('comment: ' + case_url)
            if args.formal_review:
                say('formal review: ' + submit_formal_review(args, case_url))
    except (KeyError, TypeError, RuntimeError, ValueError) as e:
        say('file_report: %s' % masked(e), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
