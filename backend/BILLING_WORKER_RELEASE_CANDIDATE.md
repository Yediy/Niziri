# Dedicated billing worker candidate (not deployed)

Base: c1327c26a5c3ccd8aa28fafbb191a4fc3f2604c6, integrated draft PR #26.
Keep production webhook disabled, billing false, checkout off. Do NOT apply
the six staged RevenueCat variables or create a production service as part
of this candidate.

## Why a separate image

The consumer's runtime closure is Python standard library and asyncpg.
It consumes verified durable PostgreSQL jobs; the API alone verifies
RevenueCat authorization/HMAC and contacts RevenueCat for reconciliation.
It does not need real JWT, Resend, reset-delivery, Stripe, RevenueCat API key,
HMAC, Redis, R2, or image libraries. This candidate does not modify the API
settings class or API authentication/authorization. Its explicit entitlement
parameter is threaded through existing projection logic, with the prior
config behavior preserved for existing callers. A worker with billing off,
missing dedicated DSN, invalid role, or absent entitlement refuses to start.

## Railway desired service settings (do not apply)

- Service name: revenuecat-webhook-worker
- Source: Yediy/Niziri, a reviewed integrated branch/commit containing this
  patch and fully passing tests. No auto-deploy from master.
- Root directory: /backend; Dockerfile: Dockerfile.billing-worker
  relative to the service root (verify generated build context).
- Image startup: python -m app.workers.revenuecat_webhook_worker
  (the Dockerfile CMD; no build-time migrations or web server).
- One replica, private networking only, no public domain, no port/HTTP
  health check, no cron. Crash alerts on startup failures.
- Variables required at approved activation: ENVIRONMENT=production
  (staging for isolated synthetic rehearsal), REVENUECAT_BILLING_ENABLED=true,
  REVENUECAT_ENTITLEMENT_ID=niziri (exact lowercase), and a sealed
  REVENUECAT_BILLING_DATABASE_URL pointing to the existing Niziri DB over
  private networking, with TLS (verify the provider connection contract before activation), using a separately generated
  runtime login/password. Do not reference the Postgres owner URL as this DSN.
  Do not share the real DSN in chat or logs. Do not start an always-on worker
  while billing is false; the disabled worker intentionally exits without
  connecting.

## Dedicated login: approval and restore safety

Migration lineage has already defined skincare_billing and converted it to
NOLOGIN in 1367b870bdcd, with queue isolation in 4e5cda3a6bb0.
The runtime role must be provisioned separately, not embedded in migrations
or source. Railway's [database support scope](https://docs.railway.com/databases#database-support-scope)
distinguishes application schema/data responsibility from manual database roles,
which may fall outside managed-template support. Existing Niziri migrations
already create roles; that is not evidence of current provider support status.
Confirm the provider's applicable support implications and obtain the owner's
approval before a production application-role change. Do not change the official
Postgres service settings or broaden owner/admin credentials. First perform an approved backup and verify exact current database,
migration lineage, role flags, privileges, no pre-existing conflicting role,
and protected tables. Use an authorized administrator in a secure PostgreSQL
session only after production approval. If the runtime login exists, inspect
its grants and rotation plan; never drop or overwrite it blindly.

For a fresh isolated synthetic DB, the provisioning sequence is:

    CREATE ROLE skincare_billing_runtime LOGIN INHERIT NOSUPERUSER
        NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
    GRANT skincare_billing TO skincare_billing_runtime;

Then use psql's interactive "\password skincare_billing_runtime" to set a
unique strong generated password, not a literal SQL string. Confirm secure
private DSN formatting and URL-encode any password delimiters. These example
statements are not authorization to execute them against production.

Confirm the group is NOLOGIN and both roles lack elevated flags. Validate
login via fresh password-auth connection; runtime membership must be solely
skincare_billing. Confirm runtime cannot SELECT/modify photos, profiles,
ordinary jobs, or modify users; ordinary runtime cannot write entitlement
or claim billing jobs. The dedicated runtime receives only the pre-existing
billing group privileges, no owner privileges or additional direct grants.
Review roles and ACLs before and after rollback/restore.

## Local evidence, December 28

Five standalone synthetic unit tests passed on CPython 3.12 in an
asyncpg-only virtual environment. Importing the worker does not load
the full API settings. Real disposable PostgreSQL 17.12 rehearsal on
loopback SCRAM authentication passed all 41 migrations to
87d41b9a264e, group NOLOGIN, password-auth rejection, actual dedicated
role validation, ordinary role rejection, ordinary queue mutation
denial, event-to-job-to-lowercase entitlement-to-ack, duplicate idempotency,
and denial of billing-role reads of photos/profiles or claims of analysis
jobs. The test persisted one synthetic SANDBOX event, one completed
job and one ACTIVE entitlement. Cluster was stopped. This proves the
worker downstream of already-durable events, not hosted HMAC receipt,
full Docker build, or real customer billing.

The reproducible `operations/billing_worker_rehearsal.py` requires an
explicit `BILLING_REHEARSAL_ALLOW_DISPOSABLE=true`, `ENVIRONMENT=staging`,
separately supplied synthetic admin/ordinary DSNs, and empty high-port loopback
database named `skincare_billing_rehearsal`. It rejects remote DSNs and
uses generated test-only runtime credentials. Run from backend with the
existing migration dependencies, never against Railway.

## Acceptance gate

Run full integrated backend suite on real PostgreSQL/Redis and this Dockerfile
build with its own security scans. In an isolated synthetic dataset verify
worker refuses startup without explicit enable/key/role, consumes exactly
one signed fixture event, makes a lowercase niziri entitlement projection,
acks the job, and duplicate delivery does not grant twice. Verify stale event,
refund/cancellation/renewal/expiration, transfer, retries, and RLS in existing
tests. No real photos or real purchases. API separately requires the six
staged vars plus dedicated billing DSN; never switch it on prematurely.
When owner approves final combined rollout, verify receiver HTTP readiness and
worker alive before enabling the production RevenueCat webhook, then test
provider test events without accepting actual charges. Production checkout
remains gated. On failure stop worker, disable webhook/billing, no broad
credential escalation. Restore only after separate approved recovery.
