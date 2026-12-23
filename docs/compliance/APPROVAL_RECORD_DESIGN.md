# Regulatory rule approval record: design (review only, not implemented)

**Status:** proposal for review. No database change has been made. The matching migration is
`docs/compliance/proposed_migration_regulatory_approvals.sql`, which is not in `migrations/` and must not be run without approval.

## Problem

Today a rule becomes ACTIVE by editing `config/regulatory_rules.json`. The file holds the status, the approver's name and the verification date together. Anyone who can edit the file can activate a rule. Nothing records who decided, on what evidence, or what the status was before.

## Design

Approvals move to an append-only record. The configuration file keeps the rule text, but its `status` is derived from the most recent approval record. A rule is ACTIVE only when a valid record exists.

### Record fields (one row per decision)

| Field | Meaning |
|---|---|
| `approval_id` | Unique ID (UUID) |
| `rule_id` | Rule identifier, for example PP-05 |
| `rule_version` | Version the decision applies to |
| `source_document_ref` | Official document reference, for example RBI/2025-26/64 |
| `source_url` | Official URL the reviewer opened |
| `source_checked_on` | Date the reviewer checked the primary official text (not the date the code was written) |
| `approver_user_id` | Named, authorised person |
| `approver_role` | Role at the time, for example REGULATORY_APPROVER |
| `decision` | ACTIVATE, KEEP_VERIFY, DEACTIVATE, SUPERSEDE, REJECT |
| `previous_status` | Status before the decision |
| `new_status` | Status after the decision |
| `effective_date` | Effective date verified from the source (required for ACTIVATE) |
| `rationale` | Free text, required, minimum length enforced |
| `approved_at` | Timestamp, set by the database |

### Rules the design enforces

1. **Named approver only.** `approver_user_id` must match an account with the REGULATORY_APPROVER role. Separation of duties: the person who edits rule text may not be the person who approves it (checked at write time against the rule's last editor).
2. **Verified source before ACTIVATE.** `source_checked_on` and `effective_date` are required. ACTIVATE is refused when either is missing, when `source_checked_on` is in the future, or when it is before the publication date.
3. **Append-only.** No UPDATE or DELETE on the table, enforced by the same trigger pattern used for other evidence tables.
4. **Status is derived.** The loader reads the latest record per rule and version. A status in the JSON file is only a cache and is ignored when a record exists. If the cache and the record disagree, the rule is VERIFY and the disagreement is reported.
5. **No activation of superseded or unverified text.** A rule that has been SUPERSEDED cannot return to ACTIVE; a new version is required.
6. **Rule version is part of the key.** A decision applies to one version only. Editing the text creates a new version, which starts at VERIFY.

### Lifecycle

```
VERIFY --(reviewer checks source; ACTIVATE)--> ACTIVE
ACTIVE --(DEACTIVATE)--> VERIFY
ACTIVE --(SUPERSEDE, new version)--> SUPERSEDED
VERIFY --(REJECT)--> VERIFY (recorded; no change)
```

### What a result records

Each finding stores the `approval_id` and `rule_version` it relied on. If the rule was VERIFY, the finding stores that instead, so the status at the time of the audit can be reconstructed.

## Open decisions for the business

1. Who holds REGULATORY_APPROVER, and is it a role or a named list?
2. Is a second approver needed for ACTIVATE (four-eyes)?
3. How long must approval records be kept? (Retention interacts with the DPDP retention work in Step 6.)

## Not in this step

- The database table, trigger and role changes (see the proposed migration).
- Any change to the existing least-privilege role. The migration would grant INSERT and SELECT to a new approver role only, and nothing else.
