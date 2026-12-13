# Niziri iPhone account beta

This is the iOS counterpart to the Android account-only beta, not a public App Store or photo-analysis release. No iOS bundle identifier is committed until it is verified on the correct Apple team.

## Owner steps

1. Sign in to [App Store Connect](https://appstoreconnect.apple.com/) with the existing Niziri developer account. Complete Apple device/2FA approval if prompted. Confirm that the correct team can access Apps and TestFlight. Only the Account Holder should accept pending Apple agreements if the console asks; don't create or pay for a duplicate account.
2. Open the existing Niziri app record and confirm the registered Bundle ID. If no app record exists, check [Certificates, Identifiers & Profiles](https://developer.apple.com/account/resources/identifiers/list) on the correct team for an existing Niziri identifier before creating anything. The Android package name and Expo project ID do not establish Apple's Bundle ID. Never send passwords, codes, certificates, private keys, or API keys in chat.

## Build and validation once access is verified

1. Set the confirmed identifier under `expo.ios.bundleIdentifier` in `mobile/app.json`. Verify the app record is assigned to that identifier. Configure iOS signing on the existing Expo project. The app record must exist before upload.
2. Run `EXPO_PUBLIC_API_BASE_URL=https://beta-api-staging.up.railway.app npm run beta:check -- --profile=testflight --platform=ios`. Build with `eas build --platform ios --profile testflight` from `mobile/` without auto-submit. This uses Apple store distribution against the staging server and keeps photos and purchases off. The Android-only `play-closed` profile is separate. Check the IPA signing, bundle ID, build number, staging connection and absence of camera/mic prompts.
3. Once upload is authorized and Apple's processing completes, verify the build in TestFlight first. Test fresh signup, sign-in, reset, full onboarding then relaunch, settings, and self-service deletion using a disposable beta account. No production data or face images. Use internal TestFlight testers already on the App Store Connect team for the first smoke test; external groups require Apple's TestFlight review as applicable. TestFlight does not publish to the public App Store.
4. Before any public submission, approve the shared support/privacy/deletion disclosures and verify the actual features, release settings, and store assets. Do not label the account-only build as supporting face scans or subscriptions.

Sources: [Apple app records](https://developer.apple.com/help/app-store-connect/create-an-app-record/add-a-new-app/), [Expo TestFlight build and submission](https://docs.expo.dev/submit/testflight/), [Apple external TestFlight groups](https://developer.apple.com/help/app-store-connect/test-a-beta-version/invite-external-testers/).
