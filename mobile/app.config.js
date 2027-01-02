const CLOSED_BETA_BLOCKED = [
  "android.permission.CAMERA",
  "android.permission.RECORD_AUDIO",
  "com.android.vending.BILLING",
];

module.exports = ({ config }) => {
  if (process.env.EXPO_PUBLIC_PRIVATE_PHOTO_ERASURE_ENABLED === "true" &&
      ["production", "preview", "play-closed"].includes(process.env.EAS_BUILD_PROFILE)) {
    throw new Error("Private photo-account erasure cannot be enabled in an ordinary release or account-only preview.");
  }
  if (process.env.NIZIRI_ANDROID_ACCOUNT_ONLY_BUILD !== "1") return config;
  return {
    ...config,
    android: {
      ...config.android,
      blockedPermissions: [
        ...new Set([...(config.android?.blockedPermissions ?? []), ...CLOSED_BETA_BLOCKED]),
      ],
    },
  };
};
