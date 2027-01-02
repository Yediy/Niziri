"""Durable private account-erasure intent with capability-scoped status."""
from alembic import op

revision = "78dd40ef537b"
down_revision = "c02e11be7da2"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE public.users
            ADD COLUMN accepted_terms_version text,
            ADD COLUMN acknowledged_privacy_version text,
            ADD COLUMN signup_acknowledged_at timestamptz;
        CREATE TABLE public.photo_account_erasure (
            receipt_hash text PRIMARY KEY CHECK (receipt_hash ~ '^[0-9a-f]{64}$'),
            user_id uuid UNIQUE REFERENCES public.users(id) ON DELETE RESTRICT,
            requested_at timestamptz NOT NULL DEFAULT now(),
            completed_at timestamptz,
            CHECK ((user_id IS NULL) = (completed_at IS NOT NULL))
        );
        ALTER TABLE public.photo_account_erasure ENABLE ROW LEVEL SECURITY;
        CREATE POLICY insert_own_photo_erasure ON public.photo_account_erasure
            FOR INSERT TO skincare_app
            WITH CHECK (user_id = nullif(current_setting('app.current_user_id', true), '')::uuid
                        AND completed_at IS NULL);
        GRANT INSERT (receipt_hash, user_id) ON public.photo_account_erasure TO skincare_app;
        CREATE FUNCTION public.lookup_photo_erasure_status(p_receipt_hash text)
        RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog
        AS $$
            SELECT CASE WHEN completed_at IS NULL THEN 'pending' ELSE 'complete' END
            FROM public.photo_account_erasure
            WHERE receipt_hash = p_receipt_hash
        $$;
        REVOKE ALL ON FUNCTION public.lookup_photo_erasure_status(text) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.lookup_photo_erasure_status(text) TO skincare_app;
    """)


def downgrade():
    # Refuse to discard pending customer intents in any environment.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM public.photo_account_erasure WHERE completed_at IS NULL) THEN
                RAISE EXCEPTION 'Refusing to discard pending photo-account erasure intents';
            END IF;
        END
        $$;
        DROP FUNCTION public.lookup_photo_erasure_status(text);
        DROP TABLE public.photo_account_erasure;
        ALTER TABLE public.users
            DROP COLUMN signup_acknowledged_at,
            DROP COLUMN acknowledged_privacy_version,
            DROP COLUMN accepted_terms_version;
    """)
