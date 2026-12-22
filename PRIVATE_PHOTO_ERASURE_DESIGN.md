# Photo-account erasure: release gate and next implementation

The account-only staging erasure function must not be reused for photo accounts:
it cannot confirm R2 deletion and does not account for in-flight analysis jobs.
The private-photo profile continues to reject the legacy DELETE /me and does not
claim that a deletion request was accepted or finished. Do not enable a UI
success state from this branch. The private test environment is synthetic-only.

This branch closes one prerequisite: each accepted photo's generated R2 object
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
