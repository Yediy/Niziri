# Niziri: first tester builds

The beta profiles test the real app, not Expo Go and not a public store release.
Purchases and face-photo capture/upload are disabled in both beta profiles. Existing production and development
profiles are unchanged. Use only dedicated test accounts and keep face-photo
uploads disabled until the test data and storage plan is approved.

| Build | EAS profile | Artifact and destination |
| --- | --- | --- |
| Android direct test | `preview` | Signed APK; install privately from Expo. Does not count toward Google Play testing. |
| Android Play closed test | `play-closed` | Signed AAB; upload to the confirmed Niziri Closed testing track, not Production. |
| iPhone direct test, after Apple enrollment | `preview` | Signed internal build for registered devices; not a TestFlight release. |

## One-time identity and backend setup

1. Use the existing Expo project for this app. From `mobile/` in an Expo-authenticated
   terminal, run `npx eas-cli@latest project:info` if already linked. Otherwise use
   `npx eas-cli@latest init --id <existing-project-uuid>` to link it. Keep the existing
   project slug and URL scheme. Do not create a duplicate project.
2. Before the first Play upload, set `expo.android.package` in `app.json` to the
   actual Niziri application ID. If Play already has a bundle on this record,
   match that package and reuse the upload signing key. Confirm the Play listing
   name is Niziri and its type/category is App / Beauty, not Game. Set the iOS
   bundle ID only after confirming it in the owner's Apple account.
3. Set `EXPO_PUBLIC_API_BASE_URL` in the Expo project's **preview** environment to
   the approved and reachable HTTPS staging API origin, without a path. It is
   public configuration, not a secret. Never add tokens or provider keys to an
   `EXPO_PUBLIC_` variable. Verify `GET /health/ready` returns 200 with
   `status: ready` from both a test phone’s network and the web preview.
4. Before handing builds to testers, verify the website’s policy, terms,
   support and deletion pages against what the build actually does. A page
   loading does not prove account deletion works. Use a dedicated inbox to verify
   that a reset email arrives and that the link successfully changes the password.

## Build and install

Run in `mobile/` on Node 22, from the branch/commit being tested:

```sh
npm ci
npm run typecheck
npm test -- --runInBand
npm run test:release
npx eas-cli@latest env:exec --environment preview 'npm run beta:check -- --profile=preview --platform=android'
npx eas-cli@latest build --platform android --profile preview
```

Install the APK on the test phone and record the EAS build ID, commit, phone model
and Android version. Keep the link private and restrict access in Expo before
sharing outside the immediate team. After the device smoke test passes, build
the Play artifact independently with
`npx eas-cli@latest build --platform android --profile play-closed`.
Do not reuse the direct-install APK for Play or treat its installs as closed-track opt-ins.

## Pass criteria before sending to testers

- Cold launch works without Metro, and a network failure is understandable.
- A dedicated tester can sign up, sign in, close/reopen the app, and sign out
  without carrying account data into another test account.
- Forgot password delivers a usable link; the new password works; the old
  password and a reused reset link are rejected.
- The privacy, terms, support and deletion links open; the actual deletion
  workflow is verified with a disposable test account.
- No real billing occurs. The app says face-photo scans are unavailable. For a
  separate full-scan beta, explicitly approve consent, image storage and retention,
  then verify the analysis worker, result display and deletion with approved test data.
- The same backend passes readiness through the web preview; web signup, login
  and reset work with the same test backend, not production data.

No public rollout is implied by passing this checklist.

## Shared web and mobile test backend

Set up an isolated Railway environment or project, not another app pointed at
the live database. Use a fresh Postgres and Redis, least-privilege runtime
database credentials, and the repository's migration procedure. For a public
HTTPS preview, apply the same production-mode safeguards (including disabled
API docs, exact allowed browser origins, and independent secrets). Set
`ACCOUNT_ONLY_BETA=true` to block both upload routes before reading an image. Keep
`ASYNC_IMAGE_STORAGE_ENABLED=false` and `REVENUECAT_BILLING_ENABLED=false`.

Use the existing backend container for both services. The API uses its normal
HTTP command and `/health/ready`. The reset worker is a separate private
always-running service with start command
`python -m app.workers.password_reset_email_worker`, with no public domain
and no HTTP healthcheck. Use the same test database and independently generated
test `PASSWORD_RESET_EMAIL_DELIVERY_KEY` on the API and worker. Put the approved
Resend configuration and a verified HTTPS reset page for the web preview in
the test environment; do not reuse the production database, JWT secret,
reset key, or a production queue. Test only a designated mailbox. Keep raw
tokens and mailbox addresses out of logs and bug reports.

Release checks, in order: test API readiness returns JSON over HTTPS; the web
preview proxy reaches that same test backend; signup/login works with a
disposable account; forgot-password delivers to the designated test inbox;
the HTTPS reset page consumes the link; the new password signs in both on
web and Android. Only then distribute the account-only beta. If requests get
429 before reaching the app logs, investigate the hosting ingress and
configured test origin; do not turn off application rate limiting.
