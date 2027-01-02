# Independent erasure journal: private candidate release checklist

This supplements PRIVATE_PHOTO_ERASURE_DESIGN.md. No production rollout, provider
approval, or actual production backup restoration is implied by this candidate.
The prior fixture wrapper remains isolated; do not enable real photo accounts on it.

## Provision and protect (requires owner approval before new paid resources)

1. Provision an independently managed PostgreSQL server with separate storage and
   restore authority. Never restore it from the app database's backup, and never
   share credentials. It only contains a deployment UUID, key fingerprint, lock flag, HMAC of the
   random account UUID, receipt SHA-256, intent and completion timestamps. It
   contains no raw user UUID, email, password, photo, analysis, or result.
2. Run the SQL script `operations/photo_erasure_journal.sql` ONCE on that database
   as its owner, passing a new immutable random UUID via psql
   `-v journal_identity=<UUID>` and SHA-256 of the generated random key bytes
   as `-v journal_key_check=<hex fingerprint>` (not the key itself). Create narrowly scoped login roles inheriting
   `niziri_journal_runtime` (API only; insert, never delete/update) and
   `niziri_journal_finalizer` (cleanup/recovery only; set completed, never delete).
   Both can read the pseudonymous ledger and lock. No public endpoint. Keep owner
   login offline. Require transport encryption/verified identity for remote PG;
   set connection SSL policy at infrastructure/DSN level. Disable parameter
   logging and never put DSN/HMAC key or low-level DB error in browser output.
3. Generate a unique cryptographically random 32-byte key (64 hex digits) and
   preserve securely outside app snapshots. Never rotate/discard it while any
   entry or recoverable snapshot can refer to it. Pin independent UUID and key
   to both API and cleanup as PHOTO_ERASURE_JOURNAL_IDENTITY and
   PHOTO_ERASURE_JOURNAL_KEY. PHOTO_ERASURE_JOURNAL_URL uses the appropriate
   narrowly restricted login per process. Analysis worker needs read-only
   SELECT privilege (do not grant insert/complete). Same-host/port is rejected
   by settings; operators must verify aliases do not point at the same server.
4. Apply app migration 87d41b9a264e to the isolated app DB, grant a separate
   eraser login the existing skincare_photo_eraser role. For offline replay only,
   provision a distinct restricted login belonging to skincare_photo_restore_replayer;
   never grant this role to API or ordinary cleanup. Enable candidate
   intake only after real provider and deletion safety verification.
   With the journal configured API startup checks for ANY restored account
   matching the independent journal. Missing/unavailable, wrong key fingerprint, locked, or unsafe
   matching accounts fail closed. While normally running, per-request guard
   rejects active or unfenced matching accounts (including lost primary commits).
   This private low-volume guard deliberately fails closed on journal outage.
   Do not use this scan for public scale without capacity testing.
5. Live erasure writes to the journal after password verification and before
   committing the app's disable/intent transaction. It only returns 202 after
   both are durable. If journal confirmation is ambiguous and local commit
   fails, the separate intent may survive and conservatively trigger replay.
   The cleanup worker refuses to finalize an account not present in the
   independent journal, and marks completion after finalizer commit.
   If completion acknowledgement fails, keep the journal entry; never
   shorten retention on a guess.

## Before restoring any backup

- Record the chosen backup creation time and confirm it is within 30 days.
  Deny any snapshot older than 30 days. Disable any PITR/backup setting that
  would retain app records past the approved 30-day maximum. Do not delete
  existing backups until owner authorizes the exact action.
- Shut down and drain ALL app, analysis, reset/email, billing, cleanup, cron
  and other data-writing services. Remove public routing/ingress and stop
  clients from reaching the DB. Stop reset and billing workers separately;
  historical versions are not journal-aware. Do NOT restore in-place while
  any process serves requests or consumes queues.
- On the INDEPENDENT journal, as owner, call
  `erasure_journal.begin_restore(identity, backup_creation_timestamp)` and commit.
  It refuses a snapshot outside the 30-day window. Verify locked=true against pinned identity. Restore only onto
  a disposable/new database with no public route; apply current migrations
  without starting clients. Keep historical backup credentials quarantined.
  Keep old and restored database access restricted; start with a fresh Redis
  namespace, no unverified sessions or cached results. Do not repoint live
  service variables yet.
- With restored DB and independent journal config, use the offline replayer and
  finalizer credentials and run `python -m operations.replay_photo_erasure fence`.
  It finds matching UUIDs via keyed comparison, re-fences matched accounts,
  revokes sessions, reconstructs missing durable intents and makes any tracked
  photo cleanup due. Only a tagged account can match. Existing conflicting
  receipts or active fences halt recovery.
- Repeat `python -m operations.replay_photo_erasure sweep` as needed. Allow
  actual quarantine time and verify R2 deletion; never age real timestamps.
  Failed storage calls leave pointers and erasures incomplete. Then run
  `python -m operations.replay_photo_erasure verify`. No matched account may
  remain. This CLI never unlocks the journal.
- Restored snapshots can lack raw object pointers written after the snapshot.
  Confirm private R2 24-hour lifecycle remains enabled, wait at least 24
  hours after all old upload/worker processes stopped, and independently
  verify no unaccounted raw images from those processes remain before
  re-enabling traffic. If unable to verify, leave the lock and ingress closed.
  Never claim restored-away rows alone prove object deletion.
- Verify two unrelated synthetic accounts and deleted account denial in a
  disposable protected rehearsal. With ALL services still stopped, only
  after successful replay, backup cap and object checks, owner records
  verification and calls `erasure_journal.finish_restore(identity, true)` (requires
  the 24-hour timer, returns true only when it unlocks) and then deploys
  verified API and workers. Refuse if journal identity or key is missing,
  journal can't be reached, or backup scope is unverified. Reset/billing
  logging and deployment checks remain separate.

## Journal retention

Only the independent owner may purge. Keep all incomplete or ambiguous entries
until confirmed, and completed entries for at least 30 days AFTER confirmed
finalization (longer if a noncompliant backup has not been removed; block
serving such backups). Before any purge, prove from backup inventory no
recoverable snapshot can predate the completion. Then owner uses a restricted
owner-only `erasure_journal.purge_completed(identity, oldest_recoverable_backup_creation_timestamp)`
(when no backups remain, pass the verified present UTC time). It rejects
unknown/out-of-policy inventory and locks, and deletes only completed entries
older than 30 days AND older than the oldest recoverable backup. Audit the
aggregate count, not tags. Never purge during
unresolved restoration. If a worker dies after finalization and before
journal completion, investigate via detached receipt, confirmed object absence
and inventory; do not age out incomplete entries. The ledger is recovery-only,
not an analytics/customer directory. Independently protect/back up this
minimal journal and never replace it with a stale copy. Keep locked if the
latest journal cannot be verified.
