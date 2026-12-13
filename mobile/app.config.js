const CLOSED_BETA_BLOCKED = [
  "android.permission.CAMERA",
  "android.permission.RECORD_AUDIO",
  "com.android.vending.BILLING",
];

module.exports = ({ config }) => {
  let result = config;
  if (process.env.NIZIRI_ANDROID_ACCOUNT_ONLY_BUILD === "1") {
    result = {
      ...result,
      android: {
        ...result.android,
        blockedPermissions: [
          ...new Set([...(result.android?.blockedPermissions ?? []), ...CLOSED_BETA_BLOCKED]),
        ],
      },
    };
  }
  if (process.env.NIZIRI_IOS_ACCOUNT_ONLY_BUILD === "1") {
    result = {
      ...result,
      plugins: result.plugins?.map((plugin) =>
        Array.isArray(plugin) && plugin[0] === "expo-camera"
          ? [plugin[0], { ...plugin[1], cameraPermission: false, microphonePermission: false, barcodeScannerEnabled: false }]
          : plugin,
      ),
    };
  }
  return result;
};
