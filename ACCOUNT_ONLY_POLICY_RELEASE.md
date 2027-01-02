# Account-only current-policy launch candidate

This is an opt-in server-side account-signup control. It neither releases
an application nor authorizes any real photo processing, billing, or
public traffic. Legal texts and actual release remain owner-reviewed.

## Candidate configuration

For the non-private account-only API candidate use all five values below.
Apply the existing Alembic migration chain through the head before the
new API serves requests; the existing revision 78dd40ef537b provides the
policy-version and signup acknowledgement fields.

```
REQUIRE_CURRENT_ACCOUNT_POLICY=true
ACCOUNT_ONLY_BETA=true
PRIVATE_PHOTO_BETA=false
ASYNC_IMAGE_STORAGE_ENABLED=false
REVENUECAT_BILLING_ENABLED=false
```

Private photo QA remains a different isolated profile, does not set this
new flag, and retains its existing current-policy checks. The new flag
defaults false so legacy beta clients retain their old signup payload.
It is independent of the photo and billing feature switches; startup
rejects a conflicting profile. The request middleware also checks
the new flag directly and refuses both POST /analyze and POST
/api/v2/analyses (including trailing slashes), before parsing any photo
body. The async flag alone would not block the historical /analyze route.

## Direct API signup

A new signup in the candidate must include JSON boolean
age_18_or_older=true, accepted_terms_version="2.0" and
acknowledged_privacy_version="2.0". The revised web and mobile
clients send these fields. Absent, false, coerced or stale values
are rejected before account creation (422). Successful signup records
both version strings and server-time signup_acknowledged_at only after
the true adult attestation and versions were validated, in the account
insert transaction. This timestamp plus the two accepted versions is
the evidence of that signup attestation, not independent age verification
and not photographic or biometric consent.

## Existing accounts and scope

Previously created beta accounts can continue authenticated login,
refresh and account management. The API does not retroactively assert
adult status or fabricate legal acceptance for old rows; old fields stay
NULL. Existing clients missing the required signup fields cannot create
new accounts once the opt-in gate is enabled: stage upgraded clients first.
Before admitting previously registered users to any future
photo-capable release, add an authenticated, explicit policy/age
re-attestation path, test legacy upgrades, and require separate current
photo consent. A legacy facial consent event cannot override the
account-only upload block. Existing policy and consent routes remain
otherwise unchanged. No production cutover, old-account re-attestation,
public erasure implementation or product compliance is proven by this
signup gate. Use synthetic staging accounts only until release gates
are satisfied.

## Verification and rollback safety

Run controlled signup/login/refresh and both image-submission probes
on a private, separately configured staging candidate before any public
deployment. Confirm migrations, approved policy versions, release client
payloads, restricted DB role, readiness, and that both image routes
return 503 without parsing an image body. Repeat the image-route probes
at the actual public edge before allowing traffic and after every
rollout. Preserve the no-photo/no-billing configuration throughout.
A production cutover requires separate owner authorization.

The old master deployment does not recognize the new policy flag and
does not implement the account-only legacy analysis middleware. Rolling
back to that image may reopen POST /analyze even if async image storage
is off. Do not roll public traffic back to that image as a remedy.
Before any traffic switch, prepare an independent fail-closed ingress
or maintenance rule that covers both legacy and async image upload
routes (including trailing slashes) and all direct API ingress paths.
If a release fails any gate, keep the protected account-only candidate
or hold the public API in maintenance/no-traffic mode while correcting
and retesting; only restore traffic to an independently verified safe
image. Do not roll back migrations or delete backups/records solely to
resolve a release failure.
