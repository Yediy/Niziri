-- Execute ONCE as dedicated journal database owner, never in app DB.
-- psql -v journal_identity=<uuid> -v journal_key_check=<sha256-of-random-key> -f operations/photo_erasure_journal.sql
BEGIN;
CREATE ROLE niziri_journal_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE niziri_journal_finalizer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE SCHEMA erasure_journal;
REVOKE ALL ON SCHEMA erasure_journal FROM PUBLIC;
CREATE TABLE erasure_journal.control (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    identity uuid UNIQUE NOT NULL,
    key_check text NOT NULL CHECK(key_check ~ '^[0-9a-f]{64}$'),
    locked boolean NOT NULL DEFAULT false,
    restore_started_at timestamptz,
    restore_snapshot_at timestamptz
);
INSERT INTO erasure_journal.control(identity,key_check) VALUES (:'journal_identity'::uuid,:'journal_key_check');
CREATE TABLE erasure_journal.entries (
    tag text PRIMARY KEY CHECK(tag ~ '^[0-9a-f]{64}$'),
    receipt_hash text NOT NULL UNIQUE CHECK(receipt_hash ~ '^[0-9a-f]{64}$'),
    requested_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    CHECK (completed_at IS NULL OR completed_at >= requested_at)
);
CREATE FUNCTION erasure_journal.record_intent(p_identity uuid,p_tag text,p_receipt text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    -- Shared row lock serializes journal admission against owner maintenance lock.
    PERFORM 1 FROM erasure_journal.control WHERE identity=p_identity AND NOT locked FOR SHARE;
    IF NOT FOUND THEN RETURN false; END IF;
    INSERT INTO erasure_journal.entries(tag,receipt_hash) VALUES(p_tag,p_receipt)
        ON CONFLICT(tag) DO NOTHING;
    RETURN EXISTS(SELECT 1 FROM erasure_journal.entries WHERE tag=p_tag AND receipt_hash=p_receipt);
END $$;
CREATE FUNCTION erasure_journal.mark_completed(p_identity uuid,p_tag text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    PERFORM 1 FROM erasure_journal.control WHERE identity=p_identity FOR SHARE;
    IF NOT FOUND THEN RETURN false; END IF;
    UPDATE erasure_journal.entries SET completed_at=coalesce(completed_at,now()) WHERE tag=p_tag;
    RETURN FOUND;
END $$;
-- Owner-only restore/expiry controls. Backup inventory and object
-- verification are external facts the owner must verify before invocation.
CREATE FUNCTION erasure_journal.begin_restore(p_identity uuid,p_snapshot_created timestamptz)
RETURNS boolean LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    IF p_snapshot_created IS NULL OR p_snapshot_created>now()
       OR p_snapshot_created<now()-interval '30 days' THEN
        RAISE EXCEPTION 'Backup outside approved 30-day window';
    END IF;
    UPDATE erasure_journal.control SET locked=true,restore_started_at=now(),restore_snapshot_at=p_snapshot_created
        WHERE identity=p_identity AND NOT locked;
    RETURN FOUND;
END $$;
CREATE FUNCTION erasure_journal.finish_restore(p_identity uuid,p_verified boolean)
RETURNS boolean LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    IF p_verified IS DISTINCT FROM true THEN RETURN false; END IF;
    UPDATE erasure_journal.control SET locked=false,restore_started_at=NULL,restore_snapshot_at=NULL
        WHERE identity=p_identity AND locked AND restore_started_at<=now()-interval '24 hours';
    RETURN FOUND;
END $$;
CREATE FUNCTION erasure_journal.purge_completed(p_identity uuid,p_oldest_snapshot_created timestamptz)
RETURNS bigint LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE removed bigint;
BEGIN
    PERFORM 1 FROM erasure_journal.control WHERE identity=p_identity AND NOT locked FOR UPDATE;
    IF NOT FOUND OR p_oldest_snapshot_created IS NULL OR p_oldest_snapshot_created>now()
       OR p_oldest_snapshot_created<now()-interval '30 days' THEN
        RAISE EXCEPTION 'Restore lock or unverified/out-of-policy backup inventory; purge refused';
    END IF;
    DELETE FROM erasure_journal.entries WHERE completed_at IS NOT NULL
       AND completed_at<least(now()-interval '30 days',p_oldest_snapshot_created);
    GET DIAGNOSTICS removed=ROW_COUNT;
    RETURN removed;
END $$;
REVOKE ALL ON FUNCTION erasure_journal.begin_restore(uuid,timestamptz),
    erasure_journal.finish_restore(uuid,boolean),erasure_journal.purge_completed(uuid,timestamptz) FROM PUBLIC;
REVOKE ALL ON FUNCTION erasure_journal.record_intent(uuid,text,text),
    erasure_journal.mark_completed(uuid,text) FROM PUBLIC;
GRANT USAGE ON SCHEMA erasure_journal TO niziri_journal_runtime,niziri_journal_finalizer;
GRANT SELECT ON erasure_journal.control,erasure_journal.entries TO niziri_journal_runtime,niziri_journal_finalizer;
GRANT EXECUTE ON FUNCTION erasure_journal.record_intent(uuid,text,text) TO niziri_journal_runtime;
GRANT EXECUTE ON FUNCTION erasure_journal.mark_completed(uuid,text) TO niziri_journal_finalizer;
COMMIT;
