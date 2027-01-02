# Private native erasure candidate (not a public release)

The shared Android/iOS Settings screen and private onboarding profile screens
can offer permanent account/retained-photo/analysis deletion after distinct
password step-up and irreversible-request acknowledgment. Consent withdrawal
is separate. The existing account-only V1 DELETE /me path is unchanged; it
must not be used to claim hard erasure for a photo account.

Enablement requires a native private development build with HTTPS origin,
EXPO_PUBLIC_PHOTO_ANALYSIS_ENABLED=true and
EXPO_PUBLIC_PRIVATE_PHOTO_ERASURE_ENABLED=true **and** GET /consent returning
required_policy_version "2.0" and photo_account_erasure_available true.
That capability is part of the separate restore-safe backend candidate;
an older server omitting it remains disabled. Ordinary preview, Play closed
and production builds explicitly disable this and reject attempts to enable
it in their release checks. Do not place gateway, storage, or operator
secrets into any EXPO_PUBLIC variable or bundled app.

The client captures the original access token, retrieves account and
capability using that same token, then persists a uniformly random
32-byte base64url receipt (43 characters) in device-only SecureStore before
POST /me/erasure. It uses the original credential, without automatic
refresh/replay, never a newly signed-in account's token. The receipt and
password are not part of navigation, query cache, logs or URLs. Status
GET /me/erasure carries only X-Niziri-Erasure-Receipt, including when no
session remains. Redirect-error is requested for these calls. The local
record is bound to the configured HTTPS origin and account, and only one
unresolved request is tracked per device; subsequent accounts cannot
overwrite it. After an ambiguous response the existing receipt is retained
and status checked; a 404 is unconfirmed, never completed/cancelled. Explicit
retry for the same account uses the original receipt. The signed-out
welcome screen permits status lookup after restart and explicit removal of
the local tracking record (not a cancellation or proof of deletion).
An accepted result clears the originating local session/query cache without
calling legacy erasure or touching a later session.

Private native device/E2E test still requires the restore-safe candidate's
verified capability, authenticated private gateway access from the device,
and a fresh signed QA build. The existing isolated web gateway injects a
server-only credential; do not embed it in a native package. Test with
disposable synthetic accounts only, including wrong password, lost response,
relaunch, account switch, status pending -> complete, consent withdrawal and
server/backup deletion. Confirm the native keychain lifecycle, Android
foreground/background navigation, HTTP credential/redirect behavior, and
iOS/Android device behavior. Tests here verify client logic and rendered
React Native surfaces, not hosting or physical device behavior.
