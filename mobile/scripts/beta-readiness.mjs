import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const PROFILES = {
  preview: { distribution: "internal", buildType: "apk" },
  "play-closed": { distribution: "store", buildType: "app-bundle" },
  testflight: { distribution: "store" },
};
const PUBLIC_PAGES = {
  EXPO_PUBLIC_PRIVACY_POLICY_URL: "/privacy",
  EXPO_PUBLIC_TERMS_URL: "/terms",
  EXPO_PUBLIC_SUPPORT_URL: "/contact",
  EXPO_PUBLIC_ACCOUNT_DELETION_URL: "/account-deletion",
};
const EAS_UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const ANDROID_PACKAGE = /^[a-z][A-Za-z0-9_]*(?:\.[a-z][A-Za-z0-9_]*)+$/;
const PLACEHOLDER = /(?:example\.(?:com|org|net)|placeholder|changeme)/i;
const PRIVATE_OR_LOCAL = /^(?:localhost$|127\.|0\.|10\.|192\.168\.|172\.(?:1[6-9]|2[0-9]|3[01])\.|\[|.*\.(?:localhost|local|internal)$)/i;

export function validateBeta({ appConfig, easConfig, env, profile = "preview", platform = "android" }) {
  const errors = [];
  if (!Object.hasOwn(PROFILES, profile)) return ["Use preview, play-closed, or testflight for beta checks."];
  if (!["android", "ios"].includes(platform)) return ["Use android or ios for platform."];
  if (profile === "play-closed" && platform !== "android") {
    return ["The play-closed profile is for Android. Use preview for iOS internal testing."];
  }

  if (profile === "testflight" && platform !== "ios") {
    return ["The testflight profile is for iOS only."];
  }

  const expo = appConfig.expo ?? appConfig;
  const projectId = expo.extra?.eas?.projectId;
  if (!EAS_UUID.test(projectId ?? "")) {
    errors.push("Link the existing Expo project and save its real extra.eas.projectId in app.json.");
  }
  const id = platform === "android" ? expo.android?.package : expo.ios?.bundleIdentifier;
  const validId = platform === "android" ? ANDROID_PACKAGE : /^[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$/;
  if (!validId.test(id ?? "") || id?.split(".").includes("example")) {
    errors.push(platform === "android"
      ? "Set android.package to the confirmed Android application ID in app.json."
      : "Set ios.bundleIdentifier to the registered Apple bundle ID in app.json.");
  }

  const base = easConfig.build?.preview;
  const selected = easConfig.build?.[profile];
  const expected = PROFILES[profile];
  if (selected?.environment !== "preview" || selected?.distribution !== expected.distribution ||
      (expected.buildType && selected?.android?.buildType !== expected.buildType) ||
      (profile !== "preview" && selected?.extends !== "preview")) {
    errors.push(expected.buildType
      ? `${profile} must use the preview environment and output a ${expected.buildType}.`
      : "testflight must inherit preview settings and use Apple store distribution.");
  }

  const configured = profile === "preview" ? base?.env : { ...base?.env, ...selected?.env };
  if (profile === "play-closed") {
    if (configured?.NIZIRI_ANDROID_ACCOUNT_ONLY_BUILD !== "1" ||
        (env.EAS_BUILD_PROFILE === "play-closed" && env.NIZIRI_ANDROID_ACCOUNT_ONLY_BUILD !== "1")) {
      errors.push("The closed-test bundle must strip camera, microphone, and billing permissions.");
    }
    if (configured?.EXPO_PUBLIC_API_BASE_URL !== "https://beta-api-staging.up.railway.app" ||
        env.EXPO_PUBLIC_API_BASE_URL !== "https://beta-api-staging.up.railway.app") {
      errors.push("The closed-test bundle must point to the approved Niziri staging API.");
    }
  }

  if (profile === "testflight") {
    if (configured?.NIZIRI_IOS_ACCOUNT_ONLY_BUILD !== "1" ||
        (env.EAS_BUILD_PROFILE === "testflight" && env.NIZIRI_IOS_ACCOUNT_ONLY_BUILD !== "1")) {
      errors.push("The TestFlight build must disable camera and microphone permission prompts.");
    }
    if (configured?.EXPO_PUBLIC_API_BASE_URL !== "https://beta-api-staging.up.railway.app" ||
        env.EXPO_PUBLIC_API_BASE_URL !== "https://beta-api-staging.up.railway.app") {
      errors.push("The TestFlight build must point to the approved Niziri staging API.");
    }
  }

  if (configured?.EXPO_PUBLIC_REVENUECAT_ENABLED !== "false" ||
      (env.EXPO_PUBLIC_REVENUECAT_ENABLED !== undefined && env.EXPO_PUBLIC_REVENUECAT_ENABLED !== "false")) {
    errors.push("Paid features must stay disabled in these beta profiles.");
  }
  if (configured?.EXPO_PUBLIC_PHOTO_ANALYSIS_ENABLED !== "false" ||
      (env.EXPO_PUBLIC_PHOTO_ANALYSIS_ENABLED !== undefined && env.EXPO_PUBLIC_PHOTO_ANALYSIS_ENABLED !== "false")) {
    errors.push("Face-photo capture and uploads must stay disabled in these beta profiles.");
  }
  for (const [key, page] of Object.entries(PUBLIC_PAGES)) {
    if (configured?.[key] !== `https://niziri.com${page}`) {
      errors.push(`${key} must point at the Niziri ${page} page in the build profile.`);
    }
  }

  try {
    const url = new URL(env.EXPO_PUBLIC_API_BASE_URL ?? "");
    if (url.protocol !== "https:" || url.pathname !== "/" || url.search || url.hash ||
        url.username || url.password || !url.hostname.includes(".") ||
        PRIVATE_OR_LOCAL.test(url.hostname) || PLACEHOLDER.test(url.hostname)) {
      throw new Error("invalid API origin");
    }
  } catch {
    errors.push("Set EXPO_PUBLIC_API_BASE_URL in EAS preview to the reachable HTTPS test API origin (no path or query).");
  }
  return errors;
}

function runCli() {
  const args = process.argv.slice(2);
  const readArg = (name) => args.find((arg) => arg.startsWith(`--${name}=`))?.slice(name.length + 3);
  const hook = args.includes("--eas-hook");
  const profile = hook ? process.env.EAS_BUILD_PROFILE : readArg("profile") ?? "preview";
  if (hook && !Object.hasOwn(PROFILES, profile)) return;
  const platform = hook ? process.env.EAS_BUILD_PLATFORM : readArg("platform") ?? (profile === "testflight" ? "ios" : "android");
  const read = (name) => JSON.parse(fs.readFileSync(new URL(`../${name}`, import.meta.url), "utf8"));
  const errors = validateBeta({ appConfig: read("app.json"), easConfig: read("eas.json"), env: process.env, profile, platform });
  if (errors.length) {
    console.error("Niziri beta config is not ready:");
    for (const error of errors) console.error(`- ${error}`);
    process.exitCode = 1;
  } else {
    process.stdout.write(`Niziri ${profile}/${platform} config passed. Now verify the API and the installed build.\n`);
  }
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) runCli();
