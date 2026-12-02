"""Render the public case folio and its successive examinations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import quote


INTRO_START = '<!-- baker-street:case-intro -->'
INTRO_END = '<!-- baker-street:case-intro-end -->'
UPDATES_START = '<!-- baker-street:case-updates -->'
UPDATES_END = '<!-- baker-street:case-updates-end -->'
VERDICTS = ('READY', 'CHANGES_REQUIRED', 'INVESTIGATION_REQUIRED', 'BLOCKED')
REVIEW_ROW = re.compile(r'(?:Review|Round) (\d+)(?: — ([A-Z_]+))?')
MAX_RECORD_BYTES = 32_768
REPAIR_BRANCH = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/-]*')
OBJECT_ID = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')


@dataclass(frozen=True)
class RepairOffer:
    """A separately published and checked repair at its recorded tip."""

    branch: str
    head: str
    checks: str


@dataclass(frozen=True)
class CaseProse:
    """The writer's title, period passages and checked verdict."""

    title: str
    opening: str
    update: str | None
    verdict: str
    closing: str
    plain: bool = False
    repair: RepairOffer | None = None


def read_prose(path: Path) -> CaseProse:
    """Read a bounded case-prose record from an ordinary UTF-8 file."""
    if path.is_symlink() or not path.is_file():
        raise ValueError('The case prose must be an ordinary file.')
    with path.open('rb') as stream:
        data = stream.read(MAX_RECORD_BYTES + 1)
    if len(data) > MAX_RECORD_BYTES:
        raise ValueError('The case prose exceeds 32 KiB.')
    try:
        record = json.loads(data.decode('utf-8'), object_pairs_hook=unique_fields)
    except (UnicodeError, ValueError) as error:
        raise ValueError('The case prose must be UTF-8 JSON with distinct fields.') from error
    fields = {'title', 'opening', 'update', 'verdict', 'closing'}
    if not isinstance(record, dict) or set(record) - {'plain', 'repair'} != fields:
        raise ValueError('The case prose requires title, opening, update, verdict and closing.')
    if not isinstance(record.get('plain', False), bool):
        raise ValueError('The case prose plain field must be a boolean.')
    repair = record.pop('repair', None)
    for name, value in record.items():
        if name == 'plain':
            continue
        if name == 'update' and value is None:
            continue
        if not isinstance(value, str) or not value.strip() or '\x00' in value:
            raise ValueError(f'The case prose field {name} must be nonempty text.')
    if len(record['title'].splitlines()) != 1 or record['verdict'] not in VERDICTS:
        raise ValueError('Supply a one-line case title and a canonical verdict.')
    return CaseProse(repair=read_repair(repair), **{
        key: value.strip() if isinstance(value, str) else value for key, value in record.items()
    })


def read_repair(record):
    if record is None:
        return None
    if not isinstance(record, dict) or set(record) != {'branch', 'head', 'checks'}:
        raise ValueError('A repair offer requires branch, head and checks.')
    if any(not isinstance(value, str) or not value.strip() or '\x00' in value for value in record.values()):
        raise ValueError('A repair offer requires nonempty text fields.')
    branch = record['branch']
    if (not REPAIR_BRANCH.fullmatch(branch) or '..' in branch or branch.endswith('.')
            or any(not part or part.startswith('.') or part.endswith('.lock') for part in branch.split('/'))
            or not OBJECT_ID.fullmatch(record['head'])):
        raise ValueError('Use a repair branch name and its full commit ID.')
    return RepairOffer(**record)


def unique_fields(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError('Duplicate case prose field.')
    return record


def utc(value: str) -> datetime:
    """Read a timezone-bearing date and express it in UTC."""
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00').replace(' UTC', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('A case timeline date is missing its timezone.')
    return stamp.astimezone(timezone.utc)


def label(text: str) -> str:
    """Put one subject line into the Mermaid timeline grammar as literal text."""
    plain = re.sub(r'[^\w .,/()—-]', ' ', text.replace(':', ' — '))
    return ' '.join(plain.split())[:130] or 'Untitled commit'


def markdown(text: str) -> str:
    """Quote scalar GitHub metadata without giving it Markdown or mention syntax."""
    escaped = escape(text, quote=False).replace('@', '&#64;')
    return re.sub(r'([\\`*_[\]~])', r'\\\1', escaped)


def block(text: str) -> str:
    """Set the writer's literary passage apart from the particulars."""
    return '\n'.join(f'> {line}' if line else '>' for line in text.splitlines())


def preserved(body: str, start: str, end: str) -> str:
    """Return the unchanged contents of one managed section."""
    if body.count(start) != 1 or body.count(end) != 1 or body.index(start) > body.index(end):
        raise ValueError('The case has lost a managed section. Recover it from the comment history.')
    return body.split(start, 1)[1].split(end, 1)[0].strip('\n')


def review_entries(rows):
    """Read round numbers and verdicts from both present and former filing rows."""
    entries = []
    for timestamp, sha, change, _, _ in rows:
        match = REVIEW_ROW.match(change)
        if not match:
            raise ValueError('A case changelog row has no review number.')
        number, verdict = match.groups()
        if entries and (int(number) < entries[-1][0]
                        or (int(number) == entries[-1][0] and (verdict or entries[-1][1]))):
            raise ValueError('Case review numbers must increase in the changelog.')
        entries.append((int(number), verdict, sha, utc(timestamp)))
    return entries


def timeline(pr, commits, reviews):
    """Interleave pinned commits and filed reviews by time, coloring by authorship."""
    events = [(stamp, 'Author commits', f'{sha[:8]} — {label(subject)}')
              for sha, stamp, subject in commits]
    events += [(stamp, 'Baker Street review', f'Review {number} — {verdict or "See archived report"}')
               for number, verdict, _, stamp in reviews]
    groups = []
    for stamp, category, subject in sorted(events, key=lambda item: item[0]):
        day = stamp.date().isoformat()
        if not groups or groups[-1][:2] != (category, day):
            groups.append((category, day, []))
        groups[-1][2].append(f'        {stamp:%Hh %Mm %Ss} : {subject}')
    panels = [timeline_panel(pr, groups[start:start+12]) for start in range(0, len(groups), 12)]
    return ('<details>\n<summary>Commit and review timeline</summary>\n\n'
            'Author commits are purple. Baker Street reviews are yellow. Times are UTC. '
            'Each review corresponds to a changelog row.\n\n'
            + '\n\n'.join(panels) + '\n\n</details>')


def timeline_panel(pr, groups):
    # Mermaid offers twelve color slots. More groups continue into another panel.
    styles = []
    lines = ['timeline', f'    title Pull request {pr} commits and reviews']
    for index, (category, day, group) in enumerate(groups):
        color = '#F5E384' if category == 'Baker Street review' else '#AE9CF3'
        styles += [f'    cScale{index}: "{color}"', f'    cScaleLabel{index}: "#241C35"']
        lines.extend([f'    section {category} — {day} · {index+1}', *group])
    diagram = '\n'.join(['---', 'config:', '  theme: base', '  themeVariables:', *styles, '---', *lines])
    return f'```mermaid\n{diagram}\n```'


def first_opening(prose, repo, pr, submitter, pull_title):
    pull = f'https://github.com/{repo}/pull/{pr}'
    evidence = f'https://github.com/{repo}/tree/baker-street/pr-{pr}'
    return f'''Thank you, @{submitter}, for submitting this pull request and for the care you put into it.

# {markdown(prose.title)}

> [!NOTE]
> _[Baker Street](https://github.com/flyingrobots/baker-street) is an automated pull request review. The visit is imagined. The findings come from examining [{markdown(pull_title)}]({pull})._

<details>
<summary>How to read this case</summary>

Start with the latest verdict and the findings and repairs. Follow their evidence links to see the observations or repeat a check. A finding and its proposed repair share a number.

</details>

<details>
<summary>Who does what</summary>

- **SHA-lock HOLMES** checks the claims against the source and results.
- **Watson** reads as a user or maintainer, then considers repairs and tests.
- **Moriarty** looks for a concrete case that could defeat a claim.
- **The decision checker** verifies that the evidence supports the verdict and required repairs.

</details>

<details>
<summary>What happens when you update this PR?</summary>

Push fixes to this same PR. Note the findings you addressed and the checks you ran. Point out any description-only amendments. On the next examination, Baker Street updates this comment in place and keeps the earlier examinations in the case history.

</details>

<details>
<summary>How to access and replay the evidence</summary>

The [evidence branch]({evidence}) has its own Git history and holds the reports and available replay materials. To bring those materials into your work, fetch the branch and extract the current round's evidence into a temporary directory.

```sh
evidence_dir=$(mktemp -d)
git fetch https://github.com/{repo}.git refs/heads/baker-street/pr-{pr} &&
  git archive --format=tar --output="$evidence_dir/exhibits.tar" FETCH_HEAD README.md round-N &&
  tar -xf "$evidence_dir/exhibits.tar" -C "$evidence_dir"
```

_Listing 1. Replace `round-N` with the round directory listed in the report links below._

Read any replay instructions among the exhibits. Exercise the relevant regression against the reviewed commit and your repair. Implementation changes belong on the pull request branch.

</details>

> [!IMPORTANT]
> This comment is updated with each examination.

{prose.opening if prose.plain else block(prose.opening)}'''


def repair_options(offer, *, repo, report_url, cherry_pick):
    round_url = report_url.rsplit('/', 1)[0].replace('/blob/', '/tree/', 1)
    parts = ['## Repair options']
    if offer:
        branch_ref = quote(offer.branch, safe='/')
        parts.append(
            f'<details>\n<summary>Use the offered repair</summary>\n\n'
            f'A checked repair is available on [`{offer.branch}`](https://github.com/{repo}/tree/{branch_ref}). '
            'From your own PR branch, fetch the branch and cherry-pick the listed commits in order. '
            'Run your checks before pushing the amended PR.\n\n'
            f'Checks recorded for the offer. {offer.checks}\n\n'
            '```sh\n'
            f'git fetch https://github.com/{repo}.git refs/heads/{offer.branch} &&\n'
            f'  git cherry-pick {" ".join(cherry_pick)}\n'
            '```\n\n</details>'
        )
    parts.append(
        '<details>\n<summary>Reproduce and repair independently</summary>\n\n'
        f'Open [this examination’s evidence]({round_url}) and use the finding’s reproduction and '
        'expected result. Make the repair on your own PR branch, then run the regression and the '
        "repository’s checks. The evidence branch contains the exhibits.\n\n</details>"
    )
    return '\n\n'.join(parts)


def render_case(prose, *, repo, pr, pull, commits, marker, row, rows, old_body,
                old_sections, report, report_url, earlier, changelog, suffix, cherry_pick=()):
    """Render an in-place case update and preserve the previous opening and rounds."""
    reviews = review_entries([*rows, row])
    if rows and not prose.update:
        raise ValueError('Supply a short return scene for an updated case.')
    if bool(old_body and INTRO_START in old_body):
        opening = preserved(old_body, INTRO_START, INTRO_END)
        updates = preserved(old_body, UPDATES_START, UPDATES_END)
    else:
        opening = first_opening(prose, repo, pr, *pull)
        updates = old_sections
    if prose.update:
        note = prose.update if prose.plain else block(prose.update)
        updates = '\n\n'.join(filter(None, (updates, note)))
    history = '\n'.join(
        f'- **Review {number} · {verdict or "See archived report"}** at `{sha}` on {stamp:%Y-%m-%d %H:%M UTC}.'
        for number, verdict, sha, stamp in reviews
    )
    links = '\n'.join(f'- [{name}]({url})' for name, url in earlier)
    acceptance = ('\n\n> [!NOTE]\n> This review accepts the examined change. '
                  'Once the remaining merge requirements are met, the reviewer or code owner can merge it when able.'
                  if prose.verdict == 'READY' else '')
    top = '\n'.join((marker, INTRO_START, opening, INTRO_END, '', UPDATES_START, updates, UPDATES_END))
    closing = prose.closing if prose.plain else block(prose.closing)
    bottom = f'## Closing account\n\n{closing}{acceptance}\n\n{changelog}{suffix}'
    summary = f'## Verdict · `{prose.verdict}`\n\n{timeline(pr, commits, reviews)}'
    record = f'### SHA-lock HOLMES’s verdict record\n\n{history}'
    archive = f'[Current report]({report_url})'
    if links:
        archive += f'\n\n<details>\n<summary>Investigator reports, case files and decision checks</summary>\n\n{links}\n\n</details>'
    sections = [top, summary, record, report]
    if prose.verdict != 'READY' or prose.repair:
        sections.append(repair_options(prose.repair, repo=repo, report_url=report_url, cherry_pick=cherry_pick))
    return '\n\n'.join([*sections, archive, bottom])
