import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import applyExpoConfig from "../app.config.js";
import { validateBeta } from "./beta-readiness.mjs";

const easConfig = JSON.parse(fs.readFileSync(new URL("../eas.json", import.meta.url), "utf8"));
const appConfig = { expo: {
  extra: { eas: { projectId: "123e4567-e89b-42d3-a456-426614174000" } },
  android: { package: "com.acme.skincare" },
  ios: { bundleIdentifier: "com.acme.skincare" },
} };
const env = { EXPO_PUBLIC_API_BASE_URL: "https://beta-api-staging.up.railway.app" };
const check = (overrides = {}) => validateBeta({ appConfig, easConfig, env, ...overrides });

test("Android preview APK and Google Play closed-test bundle pass without billing keys", () => {
  assert.deepEqual(check(), []);
  assert.deepEqual(check({ profile: "play-closed" }), []);
});
test("iOS preview works independently of the Android identifier; Play remains Android-only", () => {
  const iosOnly = structuredClone(appConfig);
  delete iosOnly.expo.android;
  assert.deepEqual(check({ appConfig: iosOnly, platform: "ios" }), []);
  assert.match(check({ profile: "play-closed", platform: "ios" })[0], /Android/);
});
test("rejects guesses and missing build identity", () => {
  const { expo } = structuredClone(appConfig);
  delete expo.extra;
  expo.android.package = "com.example.app";
  assert.match(check({ appConfig: { expo } }).join("\n"), /projectId[\s\S]*android.package/);
});
test("rejects missing, local, placeholder and non-origin API addresses", () => {
  for (const url of ["", "http://beta.acme.test", "https://localhost", "https://127.0.0.1",
    "https://10.0.0.1", "https://api.example.com", "https://beta.acme.test/docs",
    "https://beta.acme.test/?x=y", "https://test:pass@beta.acme.test"]) {
    assert.match(check({ env: { EXPO_PUBLIC_API_BASE_URL: url } }).join("\n"), /HTTPS test API origin/, url);
  }
});
test("does not permit billing credentials to turn purchases on in a beta", () => {
  assert.match(check({ env: { ...env, EXPO_PUBLIC_REVENUECAT_ENABLED: "true" } }).join("\n"), /Paid features/);
});
test("does not permit the beta environment to turn face-photo uploads on", () => {
  assert.match(check({ env: { ...env, EXPO_PUBLIC_PHOTO_ANALYSIS_ENABLED: "true" } }).join("\n"), /Face-photo/);
});
test("rejects a wrong artifact type and a broken store link", () => {
  const eas = structuredClone(easConfig);
  eas.build.preview.android.buildType = "app-bundle";
  delete eas.build.preview.env.EXPO_PUBLIC_SUPPORT_URL;
  const failed = check({ easConfig: eas }).join("\n");
  assert.match(failed, /output a apk/);
  assert.match(failed, /SUPPORT_URL/);
});


test("Play profile blocks private beta permissions without changing other builds", () => {
  const old = process.env.NIZIRI_ANDROID_ACCOUNT_ONLY_BUILD;
  try {
    delete process.env.NIZIRI_ANDROID_ACCOUNT_ONLY_BUILD;
    const config = appConfig.expo;
    assert.equal(applyExpoConfig({ config }), config);
    process.env.NIZIRI_ANDROID_ACCOUNT_ONLY_BUILD = "1";
    const result = applyExpoConfig({ config });
    assert.equal(result.android.package, config.android.package);
    assert.deepEqual(result.android.blockedPermissions, [
      "android.permission.CAMERA", "android.permission.RECORD_AUDIO", "com.android.vending.BILLING",
    ]);
    assert.equal(config.android.blockedPermissions, undefined);
  } finally {
    if (old === undefined) delete process.env.NIZIRI_ANDROID_ACCOUNT_ONLY_BUILD;
    else process.env.NIZIRI_ANDROID_ACCOUNT_ONLY_BUILD = old;
  }
});

test("Play profile rejects production API and missing native guard", () => {
  assert.match(check({
    profile: "play-closed", env: { EXPO_PUBLIC_API_BASE_URL: "https://api.niziri.com" },
  }).join("\n"), /approved Niziri staging API/);
  assert.match(check({
    profile: "play-closed", env: { ...env, EAS_BUILD_PROFILE: "play-closed" },
  }).join("\n"), /strip camera/);
});

test("TestFlight is iOS-only, uses store distribution, and requires the registered bundle identity", () => {
  assert.deepEqual(check({ profile: "testflight", platform: "ios" }), []);
  assert.match(check({ profile: "testflight", platform: "android" })[0], /iOS only/);
  const noIosId = structuredClone(appConfig);
  delete noIosId.expo.ios.bundleIdentifier;
  assert.match(check({ profile: "testflight", platform: "ios", appConfig: noIosId }).join("\n"), /registered Apple bundle ID/);
  const wrongConfig = structuredClone(easConfig);
  wrongConfig.build.testflight.distribution = "internal";
  assert.match(check({ profile: "testflight", platform: "ios", easConfig: wrongConfig }).join("\n"), /store distribution/);
});

test("TestFlight fails closed on wrong API, accidental feature enable, or missing permission guard", () => {
  const errors = check({ profile: "testflight", platform: "ios", env: {
    EAS_BUILD_PROFILE: "testflight",
    EXPO_PUBLIC_API_BASE_URL: "https://api.niziri.com",
    EXPO_PUBLIC_REVENUECAT_ENABLED: "true",
    EXPO_PUBLIC_PHOTO_ANALYSIS_ENABLED: "true",
  }}).join("\n");
  assert.match(errors, /camera and microphone/);
  assert.match(errors, /approved Niziri staging API/);
  assert.match(errors, /Paid features/);
  assert.match(errors, /Face-photo/);
});

test("TestFlight suppresses iOS permission prompts without changing original or Android config", () => {
  const prior = process.env.NIZIRI_IOS_ACCOUNT_ONLY_BUILD;
  const config = { ...appConfig.expo, plugins: ["expo-router", ["expo-camera", { cameraPermission: "Original", recordAudioAndroid: false }]] };
  try {
    process.env.NIZIRI_IOS_ACCOUNT_ONLY_BUILD = "1";
    const result = applyExpoConfig({ config });
    assert.equal(result.ios.bundleIdentifier, config.ios.bundleIdentifier);
    assert.equal(result.android, config.android);
    assert.deepEqual(result.plugins[1], ["expo-camera", {
      cameraPermission: false, microphonePermission: false, barcodeScannerEnabled: false, recordAudioAndroid: false,
    }]);
    assert.equal(config.plugins[1][1].cameraPermission, "Original");
  } finally {
    if (prior === undefined) delete process.env.NIZIRI_IOS_ACCOUNT_ONLY_BUILD;
    else process.env.NIZIRI_IOS_ACCOUNT_ONLY_BUILD = prior;
  }
});
