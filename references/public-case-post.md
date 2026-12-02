# The public case post

Use this form for the front-office comment on a pull request. It accompanies the adjudicated case file and the investigators’ separate reports. The posting authority remains in the [action charter](charter.md).

> Watson laid the amended papers upon the desk. “Shall I begin a fresh account?”
>
> “Keep the first page, if you please,” said SHA-lock HOLMES. “Add a note of the visitor’s return. The reader will wish to see what changed between the two examinations.”

## Prepare the particulars

Supply the current, checked findings as Markdown under `--report`. Put the findings that require a repair first. Introduce each with one or two relevant sentences of original late-Victorian pastiche in a blockquote. Give the scene to the investigator credited with the finding. SHA-lock HOLMES distinguishes the evidence from the inference, Watson notices what the reader would do, and Moriarty names the condition that defeats a claim. Credit corroboration where the case records it. Italicise narrative and dialogue attribution, leaving quoted speech roman. Follow with the finding, its evidence and the proposed repair. Name the checks that passed, failed, or remained unexamined. On a later round, replace the current findings and repairs, and explicitly acknowledge any earlier repairs now verified. The evidence branch preserves the earlier papers.

Supply a UTF-8 JSON object under `--case-post`. Give it these fields.

| Field | Contents |
| --- | --- |
| `title` | One-line title for the investigation. |
| `opening` | Original scene in which the submitter brings the actual problem from the pull request to SHA-lock HOLMES and Watson. Adapt the pull request’s own words into period diction. Render the exact handle when naming them and use they/them. Write unquoted Markdown lines. The filer adds the blockquote. |
| `update` | `null` on the first filing. On a later filing, a short return scene grounded in the intervening changes and verified repairs. |
| `verdict` | The checked canonical case verdict. |
| `closing` | A fresh closing scene reflecting the current verdict. |
| `repair` | Optional object with `branch`, its full `head` commit ID, and `checks` describing the observed verification. Omit it when the repair has not been verified and separately published. |
| `plain` | Optional boolean. When true, use factual, unadorned prose in the opening, update, closing, and findings, as directed by the case’s plain-voice preference. |

_Table 1. The author supplies the particulars. The filer supplies the common form and filing history._

Keep computer terminology outside literary passages. Match the account to the sealed subject and checks, including the title and scope the author actually supplied. Use evidence links which resolve from the filed comment. The filer takes the first-sentence thank-you and handle from pull request metadata. Its note links the exact pull request title. A `READY` closing includes a separate note of acceptance and leaves merging to the reviewer or code owner after all other requirements are met.

## Offer a repair

File a reproduction and proposed repair when the evidence warrants a change. The case gives the submitter directions for repeating the reproduction and making their own repair. When the case contains a verified repair and its publication was separately authorised, include the published upstream branch, its checked tip, and the recorded checks. The filer checks that the branch still names that tip and that its commits form a linear sequence from the reviewed commit. The comment offers those commits in order as an optional cherry-pick. The review still describes the examined PR until the submitter adopts the repair and the resulting head is reviewed.

## File the examination

Use the same top-level comment for every examination. Its opening title, thank-you and opening scene remain as first filed. Append one return scene for each new examination, keep each prior verdict and changelog row, and replace the current verdict, findings and closing. The collapsed timeline takes the full current commit range from the pull request and a review entry from every changelog row. Commit groups and review groups are separate.

File the evidence and companion reports before the front-office comment. Invoke `scripts/file_report.py` with `--role report --case-post case-post.json --report current-findings.md` and the ordinary filing particulars. Add `--dry-run` for a local rehearsal. Inspect the opening, the chronological timeline, the current decision and repairs, the prior verdicts, and the ending changelog. Check that the latest verdict agrees with the checked case and that each review entry corresponds to one changelog row.
