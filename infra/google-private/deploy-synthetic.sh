#!/usr/bin/env bash
# Deliberately never called from CI. Creates only synthetic Cloud Run resources
# in existing, separately approved QA data-plane project; does not execute jobs.
set -euo pipefail
: "${PROJECT_ID:?dedicated QA project required}"
: "${REGION:?region required}"
: "${IMAGE:?digest-pinned built and scanned Dockerfile.gcp image required}"
: "${SECRET_VERSION:?explicit pinned synthetic secret version required}"
: "${NIZIRI_ALLOW_SYNTHETIC_DEPLOY:?owner must approve spending and synthetic deployment separately}"
[[ "$NIZIRI_ALLOW_SYNTHETIC_DEPLOY" == "I_APPROVE_SYNTHETIC_ONLY" ]] || { echo "Not authorized" >&2; exit 1; }
[[ "$PROJECT_ID" =~ ^[a-z][a-z0-9-]{3,19}-niziri-qa$ ]] || { echo "Not an isolated QA project" >&2; exit 1; }
[[ "$REGION" =~ ^[a-z]+-[a-z]+[0-9]+$ && "$SECRET_VERSION" =~ ^[1-9][0-9]*$ ]] || exit 1
[[ "$IMAGE" =~ ^${REGION}-docker\.pkg\.dev/${PROJECT_ID}/niziri-qa/[a-z0-9_-]+@sha256:[a-f0-9]{64}$ ]] || { echo "Image must be digest-pinned in QA registry" >&2; exit 1; }
command -v gcloud >/dev/null
# No value of a password, gateway token, or DSN is accepted via command line.
COMMON=(--project="$PROJECT_ID" --region="$REGION" --image="$IMAGE"
        --network=niziri-qa --subnet=niziri-qa-run --vpc-egress=private-ranges-only)
ACCOUNT="@${PROJECT_ID}.iam.gserviceaccount.com"
DB_SECRET="DATABASE_URL=niziri-qa-db-runtime-dsn:${SECRET_VERSION},/secrets/sql-ca/ca.pem=niziri-qa-sql-ca:${SECRET_VERSION}"
PHOTO_ENV="ENVIRONMENT=staging,STORAGE_PROVIDER=gcs,PRIVATE_PHOTO_BETA=true,GCS_PROJECT=$PROJECT_ID,GCS_BUCKET=${PROJECT_ID}-niziri-synthetic,REVENUECAT_BILLING_ENABLED=false"
case "${1:-}" in
  migrate-config)
    # Admin DSN must use verified TLS and point to the empty synthetic DB only.
    # Provision restricted skincare_app password first; no migration executes here.
    gcloud run jobs deploy niziri-qa-migrate "${COMMON[@]}" \
      --service-account="niziri-qa-migrate$ACCOUNT" --command=python --args=-m,alembic,upgrade,head \
      --set-secrets="DATABASE_URL=niziri-qa-db-admin-dsn:${SECRET_VERSION},/secrets/sql-ca/ca.pem=niziri-qa-sql-ca:${SECRET_VERSION}" \
      --max-retries=0 --tasks=1 --task-timeout=15m --cpu=1 --memory=1Gi
    ;;
  api-config)
    # Caller must already have verified migration lineage and role grants.
    # Internal ingress + IAM authentication. No allUsers, custom domains or public access.
    gcloud run deploy niziri-qa-api "${COMMON[@]}" \
      --service-account="niziri-qa-api$ACCOUNT" --ingress=internal --no-allow-unauthenticated \
      --port=8000 --min-instances=0 --max-instances=1 --cpu=2 --memory=2Gi --concurrency=4 \
      --set-env-vars="$PHOTO_ENV,ASYNC_IMAGE_STORAGE_ENABLED=true,ENABLE_DOCS=false,EMAIL_PROVIDER=none,ALLOWED_ORIGINS=[],CATALOG_MARKET_OR_REGION=us" \
      --set-secrets="$DB_SECRET,REDIS_URL=niziri-qa-redis-dsn:${SECRET_VERSION},/secrets/redis-ca/ca.pem=niziri-qa-redis-ca:${SECRET_VERSION},JWT_SECRET=niziri-qa-jwt:${SECRET_VERSION},PASSWORD_RESET_EMAIL_DELIVERY_KEY=niziri-qa-delivery:${SECRET_VERSION},PRIVATE_PHOTO_GATEWAY_TOKEN=niziri-qa-gateway:${SECRET_VERSION}"
    gcloud run services add-iam-policy-binding niziri-qa-api --project="$PROJECT_ID" --region="$REGION" \
      --member="serviceAccount:niziri-qa-gateway$ACCOUNT" --role=roles/run.invoker
    ;;
  jobs-config)
    # Bounded jobs (manual invocation during synthetic E2E only; never sent real data).
    for kind in worker cleanup; do
      module=analysis_worker
      [[ "$kind" == cleanup ]] && module=image_cleanup
      gcloud run jobs deploy "niziri-qa-$kind" "${COMMON[@]}" \
        --service-account="niziri-qa-$kind$ACCOUNT" --command=python --args=-m,"app.workers.$module" \
        --set-env-vars="$PHOTO_ENV" --set-secrets="$DB_SECRET" \
        --max-retries=0 --tasks=1 --parallelism=1 --task-timeout=10m --cpu=2 --memory=2Gi
    done
    ;;
  cleanup-schedule)
    # Explicit separate action after synthetic lifecycle verification.
    gcloud run jobs add-iam-policy-binding niziri-qa-cleanup --project="$PROJECT_ID" --region="$REGION" \
      --member="serviceAccount:niziri-qa-scheduler$ACCOUNT" --role=roles/run.invoker
    gcloud scheduler jobs create http niziri-qa-cleanup --project="$PROJECT_ID" --location="$REGION" \
      --schedule="*/10 * * * *" --time-zone=Etc/UTC --http-method=POST \
      --uri="https://run.googleapis.com/v2/projects/$PROJECT_ID/locations/$REGION/jobs/niziri-qa-cleanup:run" \
      --oauth-service-account-email="niziri-qa-scheduler$ACCOUNT" --oauth-token-scope="https://www.googleapis.com/auth/cloud-platform"
    ;;
  *) echo "Specify migrate-config, api-config, jobs-config, or cleanup-schedule" >&2; exit 1 ;;
esac
