# Findings persistence — design (migration `e8b5c2d91f47`, DRAFT)

Status: implemented and tested on scratch databases only. **Not applied** to `heronidp_migrated`
or `heronidp_candidate_20261215b`; each needs explicit approval first.

## Two state dimensions

`review_status` — triage of the finding itself
| from | to |
|---|---|
| PENDING_HUMAN_REVIEW | ACCEPTED, REJECTED, NEEDS_MORE_EVIDENCE |
| NEEDS_MORE_EVIDENCE | PENDING_HUMAN_REVIEW (creator resubmits after adding evidence), ACCEPTED, REJECTED |
| ACCEPTED, REJECTED | none — terminal. A correction is a new finding that supersedes the old one. |

`status` — branch response and checker closure (ACCEPTED findings only)
| action | from | to |
|---|---|---|
| respond | OPEN, RETURNED | RESPONDED |
| return | RESPONDED | RETURNED |
| close | RESPONDED | CLOSED |
| reopen | CLOSED | OPEN |

A REJECTED or unreviewed finding allows no response and no closure. Responding never closes.

## Maker-checker rules
* Reviewer must differ from the creator; software never reviews, responds or closes.
* Closer must hold `CLOSE_FINDING`, must not be the creator, must not be the last responder
  (service and CHECK constraint `ck_finding_closer_independent`).
* NOT implemented (awaiting approval of its exact meaning): closer must differ from *every*
  identity that ever responded.
* `CREATE_FINDING` is explicit: auditors, checkers, admins/developer and the internal rule engine; not branch makers.

## Integrity
* `content_sha256` — SHA-256 over a canonical JSON of the immutable content (`src/findings/integrity.py`).
  Mutable workflow columns are excluded. Verified on every read; a mismatch blocks further workflow actions.
* `finding_evidence` — append-only; unrounded extracted/calculated/difference, rounding mode and tolerance
  are stored verbatim with a per-row hash. `financial_impact` = ROUND_HALF_UP(|difference|, 2).
* Triggers: content immutable, one dimension and one version step per update, no DELETE/TRUNCATE,
  every change needs a matching `audit_events` row at commit, no new findings on a locked case
  (`Approved`, `Under Review`, `Submitted for Checker`), loan must belong to the finding's case,
  supersession must stay in one case, one successor per finding, no cycles.

## Visibility
`audit_case_id` is mandatory; `loan_record_id` optional. Loan-linked findings follow branch/region/zone scope.
Loan-less findings are visible only to global roles and the case maker/assignee. No fallback query.

## Compatibility
`manual_findings`, its UI path and lock trigger are untouched. The UI shows reviewed findings in a new
section above them and adds them to the case finding count only when the migration is present.
