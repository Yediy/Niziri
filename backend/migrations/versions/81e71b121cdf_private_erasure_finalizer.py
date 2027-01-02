"""Private photo finalizer restricted to a dedicated worker role."""
from alembic import op

revision = "81e71b121cdf"
down_revision = "78dd40ef537b"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='skincare_photo_eraser') THEN
                CREATE ROLE skincare_photo_eraser NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
            END IF;
        END
        $$;
        CREATE FUNCTION public.ready_photo_erasures()
        RETURNS TABLE(user_id uuid) LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog AS $$
            SELECT e.user_id FROM public.photo_account_erasure e
            WHERE e.completed_at IS NULL AND e.requested_at < now() - interval '1 hour'
              AND NOT EXISTS (
                SELECT 1 FROM public.analysis_requests a
                WHERE a.user_id=e.user_id AND a.image_object_key IS NOT NULL
              )
            ORDER BY e.requested_at LIMIT 50
        $$;
        CREATE FUNCTION public.finalize_photo_erasure(p_user uuid)
        RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog AS $$
        BEGIN
            -- Same namespace as private app/worker and non-blocking across replicas.
            IF NOT pg_try_advisory_xact_lock(hashtextextended(p_user::text, 552177)) THEN
                RETURN false;
            END IF;
            PERFORM 1 FROM public.users WHERE id=p_user AND NOT is_active AND deleted_at IS NOT NULL FOR UPDATE;
            IF NOT FOUND THEN RETURN false; END IF;
            PERFORM 1 FROM public.photo_account_erasure
                WHERE user_id=p_user AND completed_at IS NULL AND requested_at < now() - interval '1 hour'
                FOR UPDATE;
            IF NOT FOUND THEN RETURN false; END IF;
            IF EXISTS (SELECT 1 FROM public.analysis_requests WHERE user_id=p_user AND image_object_key IS NOT NULL)
                OR EXISTS (SELECT 1 FROM public.user_entitlements WHERE user_id=p_user) THEN
                RETURN false;
            END IF;
            -- This profile has never offered billing; a billing row is a
            -- reason to pause, not silently delete financial records.
            DELETE FROM public.jobs WHERE job_type='analysis' AND payload->>'user_id'=p_user::text;
            DELETE FROM public.jobs j USING public.password_reset_tokens r
              WHERE r.user_id=p_user AND j.job_type='password_reset_email' AND j.payload->>'token_hash'=r.token_hash;
            DELETE FROM public.analysis_product_recommendations WHERE user_id=p_user;
            DELETE FROM public.analysis_measurements WHERE user_id=p_user;
            DELETE FROM public.analysis_results WHERE user_id=p_user;
            DELETE FROM public.analysis_requests WHERE user_id=p_user;
            DELETE FROM public.analysis_usage WHERE user_id=p_user;
            DELETE FROM public.password_reset_tokens WHERE user_id=p_user;
            DELETE FROM public.refresh_tokens WHERE user_id=p_user;
            DELETE FROM public.consent_events WHERE user_id=p_user;
            DELETE FROM public.user_ingredient_constraints WHERE user_id=p_user;
            DELETE FROM public.user_profiles WHERE user_id=p_user;
            UPDATE public.photo_account_erasure SET user_id=NULL, completed_at=now() WHERE user_id=p_user;
            DELETE FROM public.users WHERE id=p_user;
            RETURN FOUND;
        END
        $$;
        REVOKE ALL ON FUNCTION public.ready_photo_erasures(), public.finalize_photo_erasure(uuid) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.ready_photo_erasures(), public.finalize_photo_erasure(uuid) TO skincare_photo_eraser;
    """)


def downgrade():
    op.execute("DROP FUNCTION public.finalize_photo_erasure(uuid); DROP FUNCTION public.ready_photo_erasures()")
