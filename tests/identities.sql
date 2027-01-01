-- Run from the repository root using psql -X -v ON_ERROR_STOP=1 -f tests/identities.sql.
BEGIN;
CREATE SCHEMA test_synaptra_identities;
SET LOCAL search_path TO test_synaptra_identities;
CREATE TABLE users (id uuid PRIMARY KEY, password_hash text NOT NULL);
CREATE TABLE roles (name text PRIMARY KEY);
CREATE TABLE departments (id uuid PRIMARY KEY);
\ir ../app/services/identities.sql
\ir ../app/services/identities.sql
DO $$
DECLARE
    owner_id uuid := gen_random_uuid();
    member_id uuid := gen_random_uuid();
    dept uuid := gen_random_uuid();
    addr text := 'Test@example.org';
BEGIN
    INSERT INTO users (id) VALUES (owner_id), (member_id);
    INSERT INTO departments VALUES (dept);
    INSERT INTO roles VALUES ('member');
    INSERT INTO user_identities(user_id,provider,provider_user_id,email)
        VALUES (member_id,'google','subject',addr);
    BEGIN
        INSERT INTO user_identities(user_id,provider,provider_user_id,email)
            VALUES (owner_id,'google','subject','other@example.org');
        RAISE EXCEPTION 'Reused identity';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO user_identities(user_id,provider,provider_user_id,email)
            VALUES (member_id,'google','second',addr);
        RAISE EXCEPTION 'Duplicate provider link';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    INSERT INTO user_invitations(email,role_name,department_id,invited_by,created_at,expires_at)
        VALUES (addr,'member',dept,owner_id,now()-interval '3 days',now()-interval '1 day');
    BEGIN
        UPDATE user_invitations SET accepted_at=now(),accepted_by=member_id;
        RAISE EXCEPTION 'Accepted expired invitation';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    FOR n IN 1..2 LOOP
        UPDATE user_invitations SET revoked_at=now(),revoked_by=owner_id WHERE revoked_at IS NULL;
        INSERT INTO user_invitations(email,role_name,department_id,invited_by)
            VALUES (addr,'member',dept,owner_id);
    END LOOP;
    BEGIN
        INSERT INTO user_invitations(email,role_name,department_id,invited_by)
            VALUES (lower(addr),'member',dept,owner_id);
        RAISE EXCEPTION 'Duplicate pending invitation';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
    IF (SELECT count(*) FROM invitation_status WHERE status='pending') <> 1 THEN
        RAISE EXCEPTION 'Pending invitation missing';
    END IF;
    UPDATE user_invitations SET accepted_at=now(),accepted_by=member_id WHERE revoked_at IS NULL;
    IF (SELECT array_agg(status ORDER BY status) FROM invitation_status)
        IS DISTINCT FROM ARRAY['accepted','expired','revoked'] THEN
        RAISE EXCEPTION 'Incorrect status';
    END IF;
END $$;
ROLLBACK;
