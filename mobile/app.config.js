const CLOSED_BETA_BLOCKED = [
  "android.permission.CAMERA",
  "android.permission.RECORD_AUDIO",
  "com.android.vending.BILLING",
];

module.exports = ({ config }) => {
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
