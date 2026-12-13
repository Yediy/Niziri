# Niziri: Android closed-test handoff

Scope: Niziri package `com.niziri.app`, isolated Railway staging only. Do not use this description for the production website, photo-enabled build, or iOS.

## Already done

- Owner confirmed the corrected Android APK can create accounts, complete password resets, and finish onboarding without the reported loop.
- Existing Play record is under the developer account, categorized **App → Beauty**. Short and full account-only listing descriptions were saved as a draft. No release was submitted.
- Play Dashboard showed **0 of 12 opted in** and requires 14 continuous days at that count. Private APK installs, staging email allowlisting, and internal testing are separate.
- The first staging AAB, version code 2, was produced. **Do not submit it:** its merged manifest still declares camera and Play billing permissions despite features being off. Rebuild after the account-only manifest changes and store icon are final; verify the downloaded AAB again and check that its version code is unused in Play.

## Finish deletion and privacy before submitting

- Apply migration `c02e11be7da2` and deploy the matching backend to the *account-only staging* API first. Do not enable production, photo storage, or billing with this branch. Run a fresh synthetic sign-up → signup profile → erasable account case using the restricted Postgres runtime role. Test both in-app deletion and browser deletion at `/beta/account-deletion` using different synthetic accounts. Confirm the active rows, reset job, and sessions are gone; check an unrelated account remains unchanged.
- On the public `https://niziri.com/account-deletion` page, add a clearly labeled Android-test link to the verified browser deletion route. Keep a working support route for people who forgot their password or need help. Confirm who monitors that inbox and how requests are verified; do not send passwords or copies of account data by email.
- In the staging-only privacy notice disclose email/account ID, credentials and reset processing, session/security information, and skincare-profile answers. The profile asks about sensitivity, allergies, pregnancy and nursing, in addition to goals and experience. Treat those answers as potentially sensitive; do not mark the form “no health information” without reviewing the actual Google definitions, the questions the app asks, and the disclosures.
- The build is intended to disallow photo capture/upload and purchases. Verify signed manifest, staging flags, and SDK activity before answering the final Data safety and Health questions. A permission alone does not establish collection; feature flags alone do not prove the bundled app cannot request permission or an SDK doesn't transmit data.
- Identify the actual operator and monitored contact. Document actual backup expiration, support-mail retention, hosting, reset email provider, whether there are other analytics or data processors, and any lawful retention exceptions. Do not publish a policy promising immediate erasure in backups, email providers, or production until verified. The implemented erasure is limited to records in the active isolated account-only database and their related reset jobs.
- Final public paths: `/privacy`, `/terms`, `/contact`, `/account-deletion`. All load. `/privacy` and `/terms` were marked draft when verified. The last path currently drafts a support email rather than completing deletion; the new browser deletion route isn't live yet. The older suggested `/support` and `/delete-account` paths are 404.

## Store setup and user input

1. Finalize the Niziri icon (the bundled Android artwork is still a template). Export the approved logo as a 512 × 512 PNG, plus a 1024 × 500 feature graphic; use at least two actual Android beta screenshots with no personal information. Use the real tested UI, not mockups purporting to be screenshots.
2. Complete Play App content, including app access for reviewers, rating, intended audience, privacy/Data safety/Health, and other prompts based on the actual final build. Use a disposable, isolated reviewer account, never the owner's credentials. Do not declare certification or policy completion on a draft.
3. After review of the above, upload the freshly verified AAB only to **Closed testing**, select the agreed tester countries and Google accounts, and get Play approval. Return the Play opt-in URL after a track is accessible; the earlier email reset allowlist does not enroll anyone.
4. Track 12 opted-in Google Play testers for 14 consecutive days, then apply for production access if the closed test qualifies. The public full product is a separate decision: confirm web, iOS, payments, and photo analysis before promising those features.

## Official references

- [Play account deletion](https://support.google.com/googleplay/android-developer/answer/13327111)
- [Data safety](https://support.google.com/googleplay/android-developer/answer/10787469)
- [Closed testing and production access](https://support.google.com/googleplay/android-developer/answer/14151465)
- [Android configuration in Expo](https://docs.expo.dev/versions/latest/config/app/#blockedpermissions)
