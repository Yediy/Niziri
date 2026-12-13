"""Add a narrow self-erasure primitive for the account-only testing flow."""
from alembic import op

revision = "c02e11be7da2"
down_revision = "6f3a1b9c4d2e"
branch_labels = None
depends_on = None


def upgrade():
    # Privilege is contained here so the shared reset worker role does not
    # receive general DELETE on the jobs or password_reset_tokens tables.
    # The API supplies the authenticated subject in a transaction-local GUC.
    # Unknown linked records deliberately fail the final FK check, rolling
    # back *all* deletions rather than claiming an incomplete erasure.
    op.execute("""
        CREATE FUNCTION public.erase_account_beta_self()
        RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog
        AS $$
        DECLARE
            subject uuid := nullif(current_setting('app.current_user_id', true), '')::uuid;
        BEGIN
            IF subject IS NULL THEN RETURN false; END IF;
            PERFORM 1 FROM public.users
              WHERE id = subject AND is_active AND deleted_at IS NULL FOR UPDATE;
            IF NOT FOUND THEN RETURN false; END IF;

            DELETE FROM public.jobs j USING public.password_reset_tokens r
              WHERE r.user_id = subject AND j.job_type = 'password_reset_email'
                AND j.payload->>'token_hash' = r.token_hash;
            DELETE FROM public.password_reset_tokens WHERE user_id = subject;
            DELETE FROM public.refresh_tokens WHERE user_id = subject;
            DELETE FROM public.consent_events WHERE user_id = subject;
            DELETE FROM public.user_ingredient_constraints WHERE user_id = subject;
            DELETE FROM public.user_profiles WHERE user_id = subject;
            DELETE FROM public.users WHERE id = subject;
            RETURN FOUND;
        END
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.erase_account_beta_self() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.erase_account_beta_self() TO skincare_app")


def downgrade():
    op.execute("DROP FUNCTION public.erase_account_beta_self()")
