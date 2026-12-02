# Examination by GitHub Actions

> “Bring me the copy that bears the proper seal,” said Holmes. “The visitor may
> supply the papers. The commission and the key come from this office.”

A maintainer may commission a source examination of one GitHub pull request
through `.github/workflows/examination.yml`. The workflow retains the canonical
`case.json`, the sealed source, the rendered papers, and the investigators’ returned testimony as
an Actions artifact. The first examination may be made before granting authority
to file a public case.

## Commission an examination

In the Baker Street repository, select **Actions**, **Baker Street examination**,
then **Run workflow** on the default branch. Supply the pull request number,
its full head commit, and the tier. Keep `publish` false to read the papers in
the run’s artifacts. A completed workflow means the interviews and decision
check returned an admissible record. Read the `decision` field for the verdict.

For another GitHub.com repository, place a caller like this on its default
branch. Replace `FULL_AGENCY_COMMIT` with a reviewed, immutable Baker Street
commit containing this workflow.

```yaml
name: Commission Baker Street
on:
  workflow_dispatch:
    inputs:
      pr:
        required: true
        type: number
      head:
        required: true
        type: string
jobs:
  commission:
    permissions:
      contents: read
      pull-requests: read
    uses: flyingrobots/baker-street/.github/workflows/examination.yml@FULL_AGENCY_COMMIT
    with:
      pr: ${{ inputs.pr }}
      head: ${{ inputs.head }}
      tier: focused
      publish: false
    secrets:
      BAKER_STREET_EXAMINATION_KEY: ${{ secrets.BAKER_STREET_EXAMINATION_KEY }}
```

The built-in adapter uses the OpenAI Responses API. Set the repository secret
`BAKER_STREET_EXAMINATION_KEY` to a project key. The trusted Actions variable
`BAKER_STREET_MODEL` names the model and defaults to `gpt-4.1-mini`. Use a
permitted retention and budget arrangement for any material sent outside the
repository. The adapter sends GitHub’s bounded description and changed-file
patches as evidence and disables provider tools and stored response state.
Provider retention and billing remain subject to the project’s terms.
[Responses API](https://developers.openai.com/api/reference/responses/create)

## Scope and allowances

Triage commissions Holmes, reconciliation, and a separate decision check.
Focused and standard examinations add Watson, Moriarty, and Watson’s recall.
The checker has a fresh context with the original evidence and the proposed
case. Watson's recall supplies his first report to a new context. Every phase
retains its packet digest, and the case records the workflow’s instruction
commit, the source snapshot digest, the head, base, comparison merge base and title, and the
description’s SHA-256.

The examination reads at most 40 changed files and 64 KiB of sealed evidence.
Each request is bounded to 256 KiB, replies to 48 KiB, and the built-in adapter
asks for up to 3,000 output tokens per request. There are at most six single
requests with no retries. Each phase has 45 seconds within a 240-second
examination. GitHub serialises commissions for the same pull request. A new commission can
replace one already pending. Repository readers with access to the workflow run
may obtain its artifacts. Costs
depend on the selected model. The workflow neither checks out nor runs the
inspected code, including code from a fork. The diff alone may lack the callers,
runtime observations, or complete patches needed for a decision. The case then
records the unanswered obligation.

A missing or malformed adapter answer leaves an `INVESTIGATION_REQUIRED`
case when the source was sealed. An obsolete head stops the commission before
the inquiries begin. The examiner reads back the live particulars after the
decision check. If it cannot confirm the same particulars, it keeps the sealed
case with a freshness notice and withholds filing. When the decision check
completes successfully, the artifact includes a per-case `findings.jsonl`
outside the Git checkout. Preserve it in the operator's case store before
the artifact expires. Its entries contain identifiers and dispositions
without finding text. Keep the unresolved case when the run produces no
register. On cancellation the examiner kills the owned adapter
process group and records an unresolved case where the runner permits orderly
termination. A cancelled Actions job may stop before the artifact uploads.

## File a public case

Set `publish` true to authorise publication by the separate filing job. Supply
`BAKER_STREET_PUBLICATION_TOKEN` to that job with a filing account token scoped
to the target repository. It requires Contents read and write, Pull Requests
read and write, and access to read the filing account through `GET /user`.
The Action files the first public case. Continue a published case through the
[review-series procedure](../SKILL.md#accept-the-requests-instructions) with its
previous case and filing account. The filing instrument checks the live head, base,
title and description before writing, redacts the public material, places the
testimony in the repository’s evidence branch, and files the public case
and formal review. The comment links the complete case in the evidence branch
when the findings are too long for its 16 KiB report allowance. A repository
rule or GitHub's total comment size can still refuse the branch or review.

The examination key is confined to the inquiry step. The filing account token
is confined to the publication step in a separate runner. The publication job
loads the same trusted instruction commit and reads the artifact only as
bounded data. The first read-only run needs no filing token.

## Commission another adapter

A trusted caller may supply both `adapter_repository` and `adapter_sha` for
a public adapter repository and its full immutable commit. Put an executable
named `adapter` at its root. The workflow starts it only in the examination
job. Its optional credential arrives as `BAKER_STREET_ADAPTER_TOKEN`. Review
the adapter as trusted executable code before supplying it. A pull request
description, title, diff, preference file, or model reply cannot name the
adapter to run.

Every invocation receives one UTF-8 JSON object on standard input. The
`protocol` field is `baker-street/examination-1`. The `phase` selects the
reply; `instructions` carries the trusted role packet and assignment;
`evidence`, `testimony`, `provisional_findings`, `proposed_case`, and `check_ids` carry
data where present. The adapter must begin a fresh isolated inquiry on every
call, keep the trusted instructions distinct from evidence, and refrain from
executing inspected source. It must bound provider work, avoid background
workers which escape its process group, and return after writing one JSON
object to standard output. A nonzero exit or ill-formed reply leaves the
obligation unresolved.

| Phase | Reply fields |
| --- | --- |
| `watson`, `holmes`, `moriarty` | `report` |
| `adjudicate` | `decision`, `findings`, `rulings`, `summary`, `title`, `opening`, `closing`, `coverage_matrix`, `obligations` |
| `recall` | `report`, `repair_menu`, `probe_triage` |
| `checker` | `decision`, `report`, `checks` |

The `report` field takes up to 10 KiB. The one-line `title` takes 256 UTF-8
bytes. `opening` and `closing` each take 2 KiB, and `summary` takes 4 KiB.
These bounds leave room for escaping and metadata within the public readers'
32 KiB JSON allowances. Replies contain nonempty text and exactly the
documented fields. Findings, rulings, repairs and probe
triage take arrays of objects under the [record rules](../references/records.md).
The checker compares the proposed verdict with the evidence and records any
missing warrant. It returns each assigned ID, a `HOLDS`, `FAILS`, or
`UNRESOLVED` result and its evidence. A material obligation needing runnable
verification stays open in this source-only route. The operator can try a local executable with
`python -m scripts.examine_pull --help`; its adapter arguments belong to the
local operator. The repository’s tests carry a synthetic case through the built-in adapter
and a controlled HTTPS provider reply. They also exercise the open adapter
contract. A real provider account and authorised live filing are separate checks.
