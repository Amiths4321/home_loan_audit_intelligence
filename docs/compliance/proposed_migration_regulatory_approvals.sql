-- PROPOSED MIGRATION (review only). Do not run. Not in migrations/, so Alembic will not pick it up.
-- Purpose: append-only regulatory rule approval records (see APPROVAL_RECORD_DESIGN.md).
-- Preconditions to check before running: heron_block_change() exists (migration f1a2b3c4d5e6);
-- the approver role name below is agreed; the running role for the migration owns the schema.
-- Nothing here grants rights to heron_app beyond INSERT and SELECT on the new table.

BEGIN;

CREATE TABLE regulatory_rule_approvals (
    approval_id          VARCHAR(36) PRIMARY KEY,
    rule_id              VARCHAR(20)  NOT NULL,
    rule_version         VARCHAR(20)  NOT NULL,
    source_document_ref  TEXT         NOT NULL,
    source_url           TEXT         NOT NULL,
    source_checked_on    DATE         NOT NULL,
    approver_user_id     VARCHAR(120) NOT NULL,
    approver_role        VARCHAR(60)  NOT NULL,
    decision             VARCHAR(20)  NOT NULL,
    previous_status      VARCHAR(20)  NOT NULL,
    new_status           VARCHAR(20)  NOT NULL,
    effective_date       DATE,
    rationale            TEXT         NOT NULL,
    approved_at          TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT ck_reg_approval_decision CHECK (decision IN ('ACTIVATE','KEEP_VERIFY','DEACTIVATE','SUPERSEDE','REJECT')),
    CONSTRAINT ck_reg_approval_status CHECK (
        previous_status IN ('ACTIVE','DRAFT','VERIFY','SUPERSEDED') AND
        new_status IN ('ACTIVE','DRAFT','VERIFY','SUPERSEDED')),
    CONSTRAINT ck_reg_approval_rationale CHECK (length(btrim(rationale)) >= 20),
    CONSTRAINT ck_reg_approval_approver CHECK (btrim(approver_user_id) <> ''),
    CONSTRAINT ck_reg_approval_activate_needs_effective CHECK (
        decision <> 'ACTIVATE' OR effective_date IS NOT NULL),
    CONSTRAINT ck_reg_approval_activate_status CHECK (
        decision <> 'ACTIVATE' OR new_status = 'ACTIVE'),
    CONSTRAINT ck_reg_approval_checked_not_future CHECK (source_checked_on <= CURRENT_DATE)
);

CREATE INDEX ix_reg_approvals_rule ON regulatory_rule_approvals (rule_id, rule_version, approved_at);

-- Append-only: no UPDATE or DELETE (same trigger function as other evidence tables).
CREATE TRIGGER trg_regulatory_rule_approvals_append_only
    BEFORE UPDATE OR DELETE ON regulatory_rule_approvals
    FOR EACH ROW EXECUTE FUNCTION heron_block_change();

-- Least privilege: the application role may read approvals and add new ones. It cannot change or remove them.
-- Applied only if the role exists, so this script does not create roles.
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'heron_app') THEN
        GRANT SELECT, INSERT ON regulatory_rule_approvals TO heron_app;
    END IF;
END $$;

-- Rollback guard (downgrade): refuse if any approval exists.
-- DO $$ BEGIN IF (SELECT count(*) FROM regulatory_rule_approvals) > 0 THEN
--     RAISE EXCEPTION 'Downgrade refused: regulatory approvals are audit evidence'; END IF; END $$;
-- DROP TABLE regulatory_rule_approvals;

COMMIT;
