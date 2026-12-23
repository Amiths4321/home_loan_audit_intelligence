BEGIN;

CREATE TABLE IF NOT EXISTS regulatory_categories (
    category_code       VARCHAR(32) PRIMARY KEY,
    category_name       TEXT NOT NULL,
    folder_path         TEXT NOT NULL,
    default_authority   VARCHAR(32) NOT NULL
);

CREATE TABLE IF NOT EXISTS regulatory_documents (
    doc_id                  UUID PRIMARY KEY,
    category_code           VARCHAR(32) NOT NULL REFERENCES regulatory_categories(category_code),
    issuing_authority       VARCHAR(64) NOT NULL,
    document_title          TEXT NOT NULL,
    reference_number        TEXT NOT NULL,
    publication_date        DATE,
    effective_date          DATE,
    applicable_lenders      JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_url              TEXT NOT NULL,
    downloaded_at           TIMESTAMPTZ,
    lifecycle_status        VARCHAR(24) NOT NULL DEFAULT 'CURRENT'
                            CHECK (lifecycle_status IN ('CURRENT', 'HISTORICAL', 'SUPERSEDED')),
    rule_activation_locked  BOOLEAN NOT NULL DEFAULT TRUE CHECK (rule_activation_locked = TRUE),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS regulatory_document_versions (
    version_id              UUID PRIMARY KEY,
    doc_id                  UUID NOT NULL REFERENCES regulatory_documents(doc_id),
    version_label           VARCHAR(32) NOT NULL,
    storage_path            TEXT NOT NULL,
    sha256_hex              CHAR(64) NOT NULL,
    ocr_used                BOOLEAN NOT NULL DEFAULT FALSE,
    verification_status     VARCHAR(24) NOT NULL DEFAULT 'PENDING'
                            CHECK (verification_status IN ('PENDING', 'VERIFIED', 'REJECTED')),
    verified_by             TEXT,
    verified_at             TIMESTAMPTZ,
    supersedes_version_id   UUID REFERENCES regulatory_document_versions(version_id),
    amended_by_version_id   UUID REFERENCES regulatory_document_versions(version_id),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (doc_id, version_label)
);

CREATE INDEX IF NOT EXISTS idx_reg_versions_sha256 ON regulatory_document_versions (sha256_hex);

CREATE TABLE IF NOT EXISTS regulatory_page_provenance (
    provenance_id           BIGSERIAL PRIMARY KEY,
    version_id              UUID NOT NULL REFERENCES regulatory_document_versions(version_id),
    page_number             INTEGER NOT NULL CHECK (page_number >= 1),
    extraction_method       VARCHAR(24) NOT NULL CHECK (extraction_method IN ('TEXT', 'OCR', 'HYBRID')),
    text_sha256             CHAR(64) NOT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (version_id, page_number)
);

CREATE TABLE IF NOT EXISTS regulatory_audit_log (
    audit_id                BIGSERIAL PRIMARY KEY,
    doc_id                  UUID,
    version_id              UUID,
    actor_id                TEXT NOT NULL,
    actor_role              VARCHAR(32) NOT NULL CHECK (actor_role IN ('ADMIN', 'AUDITOR', 'MAKER', 'VIEWER', 'SYSTEM')),
    action                  VARCHAR(32) NOT NULL,
    metadata_json           JSONB NOT NULL DEFAULT '{}'::jsonb,
    occurred_at             TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE OR REPLACE FUNCTION prevent_audit_mutation() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'regulatory_audit_log is append-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_no_update_reg_audit
BEFORE UPDATE OR DELETE ON regulatory_audit_log
FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation();

CREATE OR REPLACE FUNCTION prevent_reg_doc_hard_delete() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'Hard delete of regulatory_documents is prohibited; mark SUPERSEDED or HISTORICAL';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_no_delete_reg_doc
BEFORE DELETE ON regulatory_documents
FOR EACH ROW EXECUTE FUNCTION prevent_reg_doc_hard_delete();

COMMIT;