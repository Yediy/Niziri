"""Narrow restore replay and normal runtime guard for independent erasure journal."""
from alembic import op

revision = "87d41b9a264e"
down_revision = "81e71b121cdf"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='skincare_photo_restore_replayer') THEN
                CREATE ROLE skincare_photo_restore_replayer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
            END IF;
        END $$;
        GRANT skincare_photo_eraser TO skincare_photo_restore_replayer;
        CREATE FUNCTION public.photo_restore_unsafe_count(p_key text,p_tags text[],p_receipts text[],p_strict boolean)
        RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
            SELECT count(*) FROM public.users u
            JOIN unnest(p_tags,p_receipts) j(tag,receipt_hash)
              ON j.tag=encode(public.hmac(convert_to(u.id::text,'UTF8'),decode(p_key,'hex'),'sha256'),'hex')
            LEFT JOIN public.photo_account_erasure e ON e.user_id=u.id
            WHERE p_strict OR u.is_active OR u.deleted_at IS NULL
              OR e.receipt_hash IS DISTINCT FROM j.receipt_hash OR e.completed_at IS NOT NULL
              OR EXISTS (SELECT 1 FROM public.refresh_tokens t WHERE t.user_id=u.id AND t.revoked_at IS NULL)
        $$;
        CREATE FUNCTION public.replay_photo_erasure(p_key text,p_tag text,p_receipt text)
        RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        DECLARE account_id uuid;
        BEGIN
            SELECT id INTO account_id FROM public.users WHERE
                encode(public.hmac(convert_to(id::text,'UTF8'),decode(p_key,'hex'),'sha256'),'hex')=p_tag;
            IF account_id IS NULL THEN RETURN false; END IF;
            IF NOT pg_try_advisory_xact_lock(hashtextextended(account_id::text,552177)) THEN
                RAISE EXCEPTION 'Account operation still active; keep restore locked';
            END IF;
            PERFORM 1 FROM public.users WHERE id=account_id FOR UPDATE;
            IF EXISTS(SELECT 1 FROM public.photo_account_erasure
                      WHERE user_id=account_id AND receipt_hash<>p_receipt) THEN
                RAISE EXCEPTION 'Mismatched erasure receipt; manual recovery required';
            END IF;
            INSERT INTO public.photo_account_erasure(receipt_hash,user_id)
                VALUES(p_receipt,account_id) ON CONFLICT(user_id) DO NOTHING;
            UPDATE public.users SET is_active=false,deleted_at=coalesce(deleted_at,now()) WHERE id=account_id;
            UPDATE public.refresh_tokens SET revoked_at=now() WHERE user_id=account_id AND revoked_at IS NULL;
            UPDATE public.analysis_requests SET image_expires_at=least(now()-interval '1 second',image_expires_at)
                WHERE user_id=account_id AND image_object_key IS NOT NULL;
            RETURN true;
        END $$;
        REVOKE ALL ON FUNCTION public.photo_restore_unsafe_count(text,text[],text[],boolean),
            public.replay_photo_erasure(text,text,text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.photo_restore_unsafe_count(text,text[],text[],boolean)
            TO skincare_app,skincare_photo_eraser;
        GRANT EXECUTE ON FUNCTION public.replay_photo_erasure(text,text,text) TO skincare_photo_restore_replayer;
    """)


def downgrade():
    # An application database can be downgraded only by explicitly
    # re-evaluating journal and backup compatibility.
    raise RuntimeError("Restore-safe erasure migration is forward-only")
