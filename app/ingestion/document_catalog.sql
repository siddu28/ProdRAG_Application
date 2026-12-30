-- Additive local migration. The caller owns the transaction.
CREATE TABLE IF NOT EXISTS document_catalog (
    document_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid REFERENCES users(id) ON DELETE CASCADE,
    source_group text NOT NULL,
    filename text NOT NULL CHECK (btrim(filename) <> ''),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((owner_id IS NULL AND source_group IN ('true','noisy'))
        OR (owner_id IS NOT NULL AND source_group = 'uploads')),
    UNIQUE NULLS NOT DISTINCT (owner_id, source_group, filename)
);

ALTER TABLE users ADD COLUMN IF NOT EXISTS is_admin boolean NOT NULL DEFAULT false;
ALTER TABLE document_catalog ADD COLUMN IF NOT EXISTS visibility text NOT NULL DEFAULT 'private'
    CHECK (visibility IN ('private','everyone','selected'));
CREATE TABLE IF NOT EXISTS document_recipients (
    document_id uuid REFERENCES document_catalog ON DELETE CASCADE,
    user_id uuid REFERENCES users ON DELETE CASCADE,
    PRIMARY KEY (document_id,user_id)
);
CREATE INDEX IF NOT EXISTS recipient_documents ON document_recipients(user_id,document_id);

-- Every reader uses the same permission check, including historical queries.
CREATE OR REPLACE FUNCTION accessible_documents(viewer uuid)
RETURNS SETOF document_catalog LANGUAGE sql STABLE AS $$
    SELECT c.* FROM document_catalog c
    WHERE c.owner_id IS NULL OR c.owner_id=viewer OR (
        EXISTS (SELECT FROM users u WHERE u.id=c.owner_id AND u.is_admin)
        AND (c.visibility='everyone' OR (c.visibility='selected' AND EXISTS (
            SELECT FROM document_recipients r WHERE r.document_id=c.document_id AND r.user_id=viewer)))
    )
$$;

CREATE TABLE IF NOT EXISTS document_versions (
    version_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id uuid NOT NULL REFERENCES document_catalog ON DELETE CASCADE,
    version_number integer NOT NULL CHECK (version_number > 0),
    content_hash text NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    raw_key text NOT NULL CHECK (raw_key <> ''),
    chunks integer NOT NULL CHECK (chunks > 0),
    profile text NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    uploaded_at timestamptz,
    effective_from timestamptz,
    effective_until timestamptz,
    source_authority text,
    last_verified_at timestamptz,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','active','superseded','expired','archived','failed')),
    supersedes uuid,
    UNIQUE (document_id, version_number),
    UNIQUE (document_id, version_id),
    FOREIGN KEY (document_id, supersedes) REFERENCES document_versions(document_id, version_id),
    CHECK (supersedes IS DISTINCT FROM version_id),
    CHECK (effective_until IS NULL OR effective_from IS NULL OR effective_until > effective_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_document_version
    ON document_versions(document_id) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS document_version_hash ON document_versions(content_hash);
-- Existing Phase 1 entries are already searchable, even while pending review.
ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS staged boolean NOT NULL DEFAULT false;
ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS normalized_content_hash text
    CHECK (normalized_content_hash ~ '^[0-9a-f]{64}$');
CREATE INDEX IF NOT EXISTS document_version_normalized_hash
    ON document_versions(normalized_content_hash) WHERE normalized_content_hash IS NOT NULL;
ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS published_at timestamptz;

-- Capture every activation, including restores of an already published version.
CREATE TABLE IF NOT EXISTS document_publications (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id uuid NOT NULL REFERENCES document_versions ON DELETE CASCADE,
    activated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS publication_history ON document_publications(version_id,event_id);
INSERT INTO document_publications(version_id,activated_at)
SELECT v.version_id,coalesce(v.published_at,now()) FROM document_versions v
WHERE NOT v.staged AND v.status IN ('active','superseded','expired')
AND NOT EXISTS (SELECT 1 FROM document_publications p WHERE p.version_id=v.version_id)
ORDER BY (v.status='active'),v.published_at,v.version_number;

CREATE OR REPLACE FUNCTION record_document_publication() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status='active' AND NOT NEW.staged AND
       (TG_OP='INSERT' OR OLD.status IS DISTINCT FROM 'active' OR OLD.staged) THEN
        INSERT INTO document_publications(version_id) VALUES(NEW.version_id);
    END IF;
    RETURN NEW;
END;
$$;
CREATE OR REPLACE TRIGGER track_document_publication
AFTER INSERT OR UPDATE OF status,staged ON document_versions
FOR EACH ROW EXECUTE FUNCTION record_document_publication();
