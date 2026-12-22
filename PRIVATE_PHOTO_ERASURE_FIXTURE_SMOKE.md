# Bounded protected Railway erasure fixture

Use only in the approved private Railway QA slot. It can age the exact named,
disposable fixture's local timestamp; it is not a production or long-lived
staging image. No external database, Redis, real account or photo belongs here.

Build with backend context and `Dockerfile.private-photo-erasure-smoke`.
Use Railway private networking (port 8000) with no API public hostname; gateway
adds the private header server-side and its UI is limited to approved testers.
Set restart policy Never. No other services or database provisioning required;
the container starts a new loopback DB/Redis and destroys temporary files on exit.

Set these private service variables (never browser variables):
- `PRIVATE_PHOTO_BETA=true`
- `PRIVATE_PHOTO_ERASURE_FIXTURE_SMOKE=true`
- `PRIVATE_PHOTO_ERASURE_FIXTURE_EMAIL=qa-erasure-<12–48 lowercase alphanumeric chars>@example.com`
- `PRIVATE_PHOTO_GATEWAY_TOKEN`: same high-entropy URL-safe token as the gateway
- `R2_BUCKET=niziri-analysis-staging-private`, `R2_ACCOUNT_ID`,
  `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, and optional HTTPS `R2_ENDPOINT`
  with access scoped only to the dedicated private bucket

Do not set or reference an external DB, Redis, or eraser DSN. The wrapper
migrates a fresh cluster via a private local Unix socket as DB owner, rotates
the application password, creates a randomized non-owner eraser login in the
NOLOGIN group, and verifies that login via its narrow ready function before
starting API intake. It starts the actual API, analysis worker and scheduled
one-shot cleanup/finalizer; the total window is 900 seconds plus shutdown.

1. Confirm `PRIVATE_PHOTO_BETA_READY` through logs and the secure web route.
   Set up the exact disposable email above with a disposable test password;
   acknowledge both notice versions and confirm 18+ for the test fixture.
   Never enter a real photo or an existing account, email or password.
2. Consent to v2.0, submit a public synthetic/non-customer fixture allowed
   for this test, wait for COMPLETED, and repeat as a rescan with a unique ID.
   Verify no temporary object remains after completion.
3. Request erasure with the test password; the API should return 202 pending.
   Keep the random receipt available in the private browser context. Verify
   prior session cannot reopen authenticated account data.
4. The next one-minute cleanup cycle ages only the matching fixture request
   in the disposable DB, only after two completed analyses, zero tracked
   objects, and no unfinished analysis. The unmodified production-style
   finalizer then independently checks eligibility and fences.
5. Receipt ultimately reports scoped live-data `complete`; confirm only the
   fixture was affected. A service restart invalidates disposable receipts
   and does not count as completion. A timeout or provider failure is not a
   pass. Stop the instance and verify no leftover fixture R2 objects.

There is no network API to alter clocks. The normal image leaves intake
disabled and has no synthetic clock action. This smoke does not certify
one-hour wall-clock cleanup or backup replay, or replace production
authorization, policy review, lifecycle and restore tests.
