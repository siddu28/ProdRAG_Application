-- Run after the account and RBAC schemas. Never infer a link from a username.
-- A NULL password means that password authentication is unavailable.
ALTER TABLE users ALTER COLUMN password_hash DROP NOT NULL;

CREATE TABLE IF NOT EXISTS google_login_challenges (
    binding_hash text PRIMARY KEY,
    nonce_hash text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (clock_timestamp() + interval '5 minutes')
);
CREATE INDEX IF NOT EXISTS google_challenge_expiry ON google_login_challenges(expires_at);

CREATE TABLE IF NOT EXISTS user_identities (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider text NOT NULL CHECK (provider = 'google'),
    provider_user_id text NOT NULL CHECK (length(btrim(provider_user_id)) BETWEEN 1 AND 255),
    email text NOT NULL CHECK (email = btrim(email) AND length(email) BETWEEN 3 AND 254),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider, provider_user_id),
    UNIQUE (user_id, provider)
);

ALTER TABLE user_identities ADD COLUMN IF NOT EXISTS display_name varchar(120);

CREATE TABLE IF NOT EXISTS user_invitations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email text NOT NULL CHECK (email = btrim(email) AND length(email) BETWEEN 3 AND 254),
    role_name text NOT NULL REFERENCES roles(name),
    department_id uuid NOT NULL REFERENCES departments(id),
    invited_by uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '48 hours'),
    accepted_at timestamptz,
    accepted_by uuid REFERENCES users(id),
    revoked_at timestamptz,
    revoked_by uuid REFERENCES users(id),
    CHECK (expires_at > created_at),
    CHECK ((accepted_at IS NULL) = (accepted_by IS NULL)),
    CHECK ((revoked_at IS NULL) = (revoked_by IS NULL)),
    CHECK (accepted_at IS NULL OR (revoked_at IS NULL AND
           accepted_at >= created_at AND accepted_at < expires_at)),
    CHECK (revoked_at IS NULL OR revoked_at >= created_at)
);

CREATE TABLE IF NOT EXISTS invitation_delivery (
    invitation_id uuid PRIMARY KEY REFERENCES user_invitations(id) ON DELETE CASCADE,
    token_hash text UNIQUE,
    delivery text NOT NULL DEFAULT 'sending' CHECK (delivery IN ('sending','sent','local','failed')),
    confirmation_hash text UNIQUE,
    confirm_until timestamptz,
    subject text,
    display_name varchar(120)
);

-- Explicitly close expired rows before reissuing in the same transaction.
CREATE UNIQUE INDEX IF NOT EXISTS invitation_open_email ON user_invitations(lower(email))
    WHERE accepted_at IS NULL AND revoked_at IS NULL;

CREATE OR REPLACE VIEW invitation_status AS
SELECT i.*, CASE WHEN accepted_at IS NOT NULL THEN 'accepted'
                 WHEN revoked_at IS NOT NULL AND revoked_at < expires_at THEN 'revoked'
                 WHEN expires_at <= now() THEN 'expired'
                 ELSE 'pending' END AS status
FROM user_invitations i;
