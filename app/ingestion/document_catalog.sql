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

-- Seed only newly created roles. Restarting must never restore revoked grants.
CREATE TABLE IF NOT EXISTS roles (name text PRIMARY KEY);
CREATE TABLE IF NOT EXISTS permissions (name text PRIMARY KEY);
CREATE TABLE IF NOT EXISTS role_permissions (
    role_name text REFERENCES roles(name) ON DELETE CASCADE,
    permission text REFERENCES permissions(name) ON DELETE CASCADE,
    PRIMARY KEY (role_name, permission)
);
INSERT INTO permissions(name) VALUES
    ('chat.ask'), ('documents.read'), ('documents.upload'), ('documents.revise'),
    ('documents.publish'), ('documents.share'), ('departments.share'),
    ('users.manage'), ('audit.read')
ON CONFLICT DO NOTHING;

WITH seeded AS (
    INSERT INTO roles(name) VALUES ('admin'), ('manager'), ('editor'), ('viewer'), ('member')
    ON CONFLICT DO NOTHING RETURNING name
), grants(permission, permitted_roles) AS (VALUES
    ('chat.ask', ARRAY['admin','manager','editor','viewer','member']),
    ('documents.read', ARRAY['admin','manager','editor','viewer','member']),
    ('documents.upload', ARRAY['admin','manager','editor','member']),
    ('documents.revise', ARRAY['admin','manager','editor','member']),
    ('documents.publish', ARRAY['admin','manager','member']),
    ('documents.share', ARRAY['admin']),
    ('departments.share', ARRAY['admin','manager']),
    ('users.manage', ARRAY['admin']),
    ('audit.read', ARRAY['admin'])
)
INSERT INTO role_permissions(role_name, permission)
SELECT seeded.name, grants.permission FROM seeded JOIN grants ON seeded.name=ANY(grants.permitted_roles);

ALTER TABLE users ADD COLUMN IF NOT EXISTS role_name text NOT NULL DEFAULT 'member' REFERENCES roles(name);
-- One-time upgrade. Preserve the original flag for migration history only.
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_attribute WHERE attrelid='users'::regclass
               AND attname='is_admin' AND NOT attisdropped) THEN
        UPDATE users SET role_name='admin' WHERE is_admin;
        ALTER TABLE users RENAME COLUMN is_admin TO admin_before_rbac;
    END IF;
END $$;

ALTER TABLE users ADD COLUMN IF NOT EXISTS is_active boolean NOT NULL DEFAULT true;
CREATE OR REPLACE VIEW user_permissions AS
SELECT u.id AS user_id, rp.permission FROM users u
JOIN role_permissions rp ON rp.role_name=u.role_name WHERE u.is_active;

CREATE TABLE IF NOT EXISTS departments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 64)
);
CREATE UNIQUE INDEX IF NOT EXISTS department_name_unique ON departments(lower(name));
CREATE TABLE IF NOT EXISTS department_members (
    user_id uuid REFERENCES users ON DELETE CASCADE,
    department_id uuid REFERENCES departments ON DELETE CASCADE,
    PRIMARY KEY(user_id,department_id)
);
CREATE INDEX IF NOT EXISTS members_by_department ON department_members(department_id,user_id);
CREATE TABLE IF NOT EXISTS document_departments (
    document_id uuid REFERENCES document_catalog ON DELETE CASCADE,
    department_id uuid REFERENCES departments ON DELETE CASCADE,
    PRIMARY KEY(document_id,department_id)
);

-- Check the publisher's current permissions and membership at read time too.
CREATE OR REPLACE VIEW shareable_departments AS
SELECT p.user_id,d.id AS department_id,d.name
FROM user_permissions p CROSS JOIN departments d
WHERE p.permission='departments.share' AND (
    EXISTS (SELECT FROM user_permissions a WHERE a.user_id=p.user_id AND a.permission='documents.share')
    OR EXISTS (SELECT FROM department_members m WHERE m.user_id=p.user_id AND m.department_id=d.id)
);

ALTER TABLE document_catalog ADD COLUMN IF NOT EXISTS visibility text NOT NULL DEFAULT 'private';
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_constraint WHERE conrelid='document_catalog'::regclass
                   AND conname='document_visibility_v2') THEN
        ALTER TABLE document_catalog DROP CONSTRAINT IF EXISTS document_catalog_visibility_check,
            ADD CONSTRAINT document_visibility_v2 CHECK (visibility IN ('private','everyone','selected','departments'));
    END IF;
END $$;
CREATE TABLE IF NOT EXISTS document_recipients (
    document_id uuid REFERENCES document_catalog ON DELETE CASCADE,
    user_id uuid REFERENCES users ON DELETE CASCADE,
    PRIMARY KEY (document_id,user_id)
);
CREATE INDEX IF NOT EXISTS recipient_documents ON document_recipients(user_id,document_id);

ALTER TABLE document_catalog ADD COLUMN IF NOT EXISTS access_from timestamptz;
ALTER TABLE document_catalog ADD COLUMN IF NOT EXISTS access_until timestamptz;

-- Every reader uses the same permission check, including historical queries.
CREATE OR REPLACE FUNCTION accessible_documents(viewer uuid)
RETURNS SETOF document_catalog LANGUAGE sql STABLE AS $$
    SELECT c.* FROM document_catalog c
    WHERE EXISTS (SELECT FROM user_permissions WHERE user_id=viewer AND permission='documents.read')
    AND (c.owner_id IS NULL OR c.owner_id=viewer OR (
        (c.access_from IS NULL OR c.access_from <= statement_timestamp())
        AND (c.access_until IS NULL OR statement_timestamp() < c.access_until)
        AND ((
        EXISTS (SELECT FROM user_permissions WHERE user_id=c.owner_id AND permission='documents.share')
        AND (c.visibility='everyone' OR (c.visibility='selected' AND EXISTS (
            SELECT FROM document_recipients r WHERE r.document_id=c.document_id AND r.user_id=viewer)))
    ) OR (c.visibility='departments' AND EXISTS (
        SELECT FROM document_departments dd
        JOIN department_members m USING(department_id)
        JOIN shareable_departments publisher USING(department_id)
        WHERE dd.document_id=c.document_id AND m.user_id=viewer AND publisher.user_id=c.owner_id
    )))))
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
-- Stable audience identity, independent of membership churn and temporary access dates.
CREATE OR REPLACE VIEW document_audiences AS
SELECT c.document_id,c.owner_id, ARRAY[c.visibility] ||
    CASE WHEN c.visibility='departments' THEN ARRAY(
        SELECT department_id::text FROM document_departments WHERE document_id=c.document_id ORDER BY department_id)
    WHEN c.visibility='selected' THEN ARRAY(
        SELECT user_id::text FROM document_recipients WHERE document_id=c.document_id ORDER BY user_id)
    ELSE ARRAY[]::text[] END AS audience
FROM document_catalog c;
ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS staged_audience text[];
UPDATE document_versions v SET staged_audience=a.audience FROM document_audiences a
WHERE v.document_id=a.document_id AND v.staged AND v.staged_audience IS NULL;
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

-- Seed review authority only once so manual revocations survive restarts.
WITH added AS (
    INSERT INTO permissions(name) VALUES ('documents.review') ON CONFLICT DO NOTHING RETURNING name
)
INSERT INTO role_permissions(role_name,permission)
SELECT r.name,added.name FROM roles r CROSS JOIN added WHERE r.name IN ('admin','manager');

CREATE TABLE IF NOT EXISTS document_reviews (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    version_id uuid NOT NULL REFERENCES document_versions ON DELETE CASCADE,
    base_version uuid NOT NULL REFERENCES document_versions ON DELETE CASCADE,
    reviewer_id uuid NOT NULL REFERENCES users,
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','approved','rejected','withdrawn')),
    submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    decided_at timestamptz,
    note text NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_review ON document_reviews(version_id) WHERE state='pending';
CREATE INDEX IF NOT EXISTS review_inbox ON document_reviews(reviewer_id,state);

CREATE TABLE IF NOT EXISTS document_comparisons (
    document_id uuid NOT NULL,
    previous_id uuid NOT NULL,
    incoming_id uuid NOT NULL,
    algorithm text NOT NULL,
    report jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY(previous_id,incoming_id,algorithm),
    CHECK (previous_id <> incoming_id),
    FOREIGN KEY(document_id,previous_id) REFERENCES document_versions(document_id,version_id) ON DELETE CASCADE,
    FOREIGN KEY(document_id,incoming_id) REFERENCES document_versions(document_id,version_id) ON DELETE CASCADE
);

-- Reviewers receive only explicitly submitted drafts. Recheck eligibility on every read and decision.
CREATE OR REPLACE FUNCTION eligible_reviewers(author uuid) RETURNS SETOF uuid LANGUAGE sql STABLE AS $$
    SELECT p.user_id FROM user_permissions p
    WHERE p.permission='documents.review' AND p.user_id<>author
    AND EXISTS (SELECT FROM user_permissions WHERE user_id=p.user_id AND permission='documents.publish')
    AND EXISTS (SELECT FROM user_permissions WHERE user_id=author AND permission='documents.revise')
    AND (EXISTS (SELECT FROM user_permissions WHERE user_id=p.user_id AND permission='users.manage')
         OR EXISTS (SELECT FROM department_members a JOIN department_members b USING(department_id)
                    WHERE a.user_id=author AND b.user_id=p.user_id))
$$;
