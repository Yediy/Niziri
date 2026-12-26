# Photo-account erasure: release gate and next implementation

The account-only staging erasure function must not be reused for photo accounts:
it cannot confirm R2 deletion and does not account for in-flight analysis jobs.
The private-photo profile continues to reject the legacy DELETE /me. The
separate receipt-based route and dedicated-role finalizer below are disabled
by default pending private provider and backup-restore verification. The
private test environment is synthetic-only.

The first prerequisite is durable upload tracking: each accepted photo's generated R2 object
key and expiry commit on the owning request before R2 receives bytes. If the
reference write fails, nothing is uploaded. If the PUT times out, its response
is lost, or the process dies, a committed pointer remains for the scheduled
sweep. The queue transaction still follows the PUT; an enqueue failure can
delete the object and clear the pointer only after deletion is confirmed.
This change does not identify historic orphans from older builds, change R2
object lifecycle, or prove that the scheduler met the one-hour target.

## Target workflow for actual deletion

1. Authenticated account holder submits an explicit deletion request with
   password reauthentication. Snapshot no password or photo. In one database
   transaction, disable account, revoke refresh sessions, and persist a
   durable intent and unguessable, separately scoped status receipt. Never
   promise completion on the acceptance response. Prefer a narrow status
   response without user identifiers or image paths.
2. Fence upload admission and job execution against the intent across all
   replicas. Keep durable per-user upload/worker operation leases and wait for
   any existing operations (including blocking storage calls that can finish
   after async cancellation) to drain. New work must fail before object writes
   and workers must not publish results after the fence. Handle stale-worker
   progress without clearing object pointers prematurely. Do not hold the
   caller's account-row lock while taking a second connection from a bounded
   pool: concurrent users could exhaust the pool and deadlock.
3. Enumerate the fenced user's durable object pointers, delete and verify
   absence from the exact private bucket. Treat storage timeout/outage as
   pending, not success. Persist retry state with capped backoff, keep failed
   pointers, and alert on old intents. Test a delayed PUT and abandoned worker
   before reporting success; verify R2 lifecycle for any legacy orphan
   protection, rather than inferring it from bucket privacy.
4. After storage is confirmed absent and upload/worker fences still hold,
   tombstone/cancel that user's pending jobs and hard-delete only matching
   data in a controlled transaction (analysis measurements/recommendations/
   results/requests, usage, routines/profile, auth tokens, consent, reset
   records, account, and applicable billing references). Check every foreign
   key and owner-specific queue payload. Derive authorization from a secure
   account/job binding; do not let app-role callers erase other users via a
   broadly granted SECURITY DEFINER procedure. A DB error rolls back data
   deletion and leaves the intent retryable. Report "complete" only after
   this transaction commits and the final status is durable.
5. Verify a real disposable account end to end, plus no-consent/other-user
   isolation, wrong password, concurrent races, R2 outage, interrupted retry,
   scheduler cadence, and backup retention separately. If a privacy request
   arrives before automated deletion is ready, use the approved verified
   support process; do not claim any manual or automatic outcome until the
   scoped obligations have been verified. A completed live-system deletion
   is distinct from backup aging under the separate retention policy.

## Implemented isolated candidate (not a release)

- The legacy DELETE /me is still blocked for photo accounts. The private
  POST /me/erasure route is a different operation and defaults off
  (`PRIVATE_PHOTO_ERASURE_INTAKE_ENABLED=false`). When explicitly enabled in
  protected staging, it requires a signed-in account and the password again;
  it accepts an optional locally generated 32-byte base64url receipt. The 202
  receipt means **pending**; uploads and auth for that account do not stay open.
  GET /me/erasure reads `X-Niziri-Erasure-Receipt` via the private gateway,
  without needing the revoked account session. Do not store or log the receipt
  in a URL, analytics event, or persistent browser storage.
- Configure the private workers with `PRIVATE_PHOTO_BETA=true`. The API
  upload, CV execution and expiry sweep share a bounded dedicated connection
  advisory fence for each account. Private CV checks active current consent
  before opening the image, and result commit checks the account row lock.
  Queue/CV already in progress is not described as cancelled; finalization
  waits for the fence. The raw pointer is committed before PUT. A lease-holder
  process loss is protected by the pre-committed pointer, bounded SDK attempts,
  a one-hour minimum quarantine, and the separate 24-hour bucket lifecycle
  backup. Test interrupted worker/process and Railway scheduling separately.
- Cleanup runs first; no object key is cleared before successful deletion or
  storage confirmation of absence. The finalizer then waits for zero remaining
  tracked keys, one-hour minimum age of intake, and an unlocked account. It
  removes same-account records/queue work transactionally. Failures leave the
  intent pending. Its separate credential is `PHOTO_ERASURE_DATABASE_URL`,
  with a login granted only the migration-created NOLOGIN
  `skincare_photo_eraser` role in the private DB. Do not reuse an owner or app
  DSN. The app role is denied finalization. A disabled-but-unmapped, unrelated
  or unknown billing/FK relation cannot be silently erased or claim success.
- The synthetic 15-minute wrapper deliberately does not enable intake or
  provision the finalizer role. Its runtime is too short for the one-hour
  safety quarantine. A persistent isolated synthetic environment with
  dedicated scheduling and R2 credentials is necessary for a timed provider
  smoke. Code and local integration tests are not evidence those services ran.
- A complete receipt means scoped **live** database erasure and confirmed
  removal of tracked primary R2 objects; it does not prove backups were deleted,
  expired or restored safely. Keep any backup on a recovery-only path for at
  most 30 days. Before a restored snapshot can ever serve clients, replay
  erasure requests from a separately stored restricted audit source or
  independent non-PII tombstone ledger, and verify that public access stays
  disabled through replay. That independent ledger/restore exercise is not
  implemented by this branch; treat it as a release blocker rather than
  claiming a restored copy is privacy-safe.

## Independent restore candidate follow-up

The next candidate introduces a separate pseudonymous journal plus fail-closed
startup/runtime and offline replay safeguards. See
[restore runbook](backend/operations/PHOTO_ERASURE_RESTORE_RUNBOOK.md). A provider
deployment and real restore rehearsal still require separate provisioning and
approval; this does not authorize production image intake.
