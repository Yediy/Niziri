/* eslint-disable @typescript-eslint/no-require-imports -- dynamic
 * require() is required here: jest.resetModules() + a fresh require()
 * per test is the only way to re-evaluate config.ts's module-level
 * validation with different env/__DEV__ values each time; a static
 * import is evaluated once and can't be re-triggered. */
const dev = globalThis as unknown as { __DEV__: boolean };

describe("API_BASE_URL production HTTPS enforcement", () => {
  const originalDev = dev.__DEV__;
  const originalUrl = process.env.EXPO_PUBLIC_API_BASE_URL;

  afterEach(() => {
    dev.__DEV__ = originalDev;
    process.env.EXPO_PUBLIC_API_BASE_URL = originalUrl;
    jest.resetModules();
  });

  it("accepts an http:// origin in development", () => {
    jest.resetModules();
    dev.__DEV__ = true;
    process.env.EXPO_PUBLIC_API_BASE_URL = "http://localhost:8000";

    const { API_BASE_URL } = require("@/constants/config");
    expect(API_BASE_URL).toBe("http://localhost:8000");
  });

  it("throws if a production build's origin is not https://", () => {
    jest.resetModules();
    dev.__DEV__ = false;
    process.env.EXPO_PUBLIC_API_BASE_URL = "http://api.example.com";

    expect(() => require("@/constants/config")).toThrow(/https/i);
  });

  it("accepts an https:// origin in a production build", () => {
    jest.resetModules();
    dev.__DEV__ = false;
    process.env.EXPO_PUBLIC_API_BASE_URL = "https://api.example.com";

    const { API_BASE_URL } = require("@/constants/config");
    expect(API_BASE_URL).toBe("https://api.example.com");
  });

  it("throws when the env var is entirely unset", () => {
    jest.resetModules();
    delete process.env.EXPO_PUBLIC_API_BASE_URL;

    expect(() => require("@/constants/config")).toThrow(/EXPO_PUBLIC_API_BASE_URL/);
  });
});

describe("private erasure config", () => {
  const keys = [
    "EXPO_PUBLIC_API_BASE_URL", "EXPO_PUBLIC_PHOTO_ANALYSIS_ENABLED",
    "EXPO_PUBLIC_PRIVATE_PHOTO_ERASURE_ENABLED", "EXPO_PUBLIC_REVENUECAT_ENABLED",
  ];
  const saved = Object.fromEntries(keys.map((key) => [key, process.env[key]]));
  afterEach(() => {
    for (const key of keys) {
      if (saved[key] === undefined) delete process.env[key];
      else process.env[key] = saved[key];
    }
    jest.resetModules();
  });
  it("requires both private build flags, no billing, and an HTTPS origin rather than a URL path", () => {
    process.env.EXPO_PUBLIC_API_BASE_URL = "https://test.invalid";
    process.env.EXPO_PUBLIC_PHOTO_ANALYSIS_ENABLED = "true";
    delete process.env.EXPO_PUBLIC_REVENUECAT_ENABLED;
    delete process.env.EXPO_PUBLIC_PRIVATE_PHOTO_ERASURE_ENABLED;
    jest.resetModules();
    expect(require("@/constants/config").PRIVATE_PHOTO_ERASURE_ENABLED).toBe(false);
    process.env.EXPO_PUBLIC_PRIVATE_PHOTO_ERASURE_ENABLED = "true";
    jest.resetModules();
    expect(require("@/constants/config").PRIVATE_PHOTO_ERASURE_ENABLED).toBe(true);
    process.env.EXPO_PUBLIC_REVENUECAT_ENABLED = "true";
    jest.resetModules();
    expect(require("@/constants/config").PRIVATE_PHOTO_ERASURE_ENABLED).toBe(false);
    delete process.env.EXPO_PUBLIC_REVENUECAT_ENABLED;
    process.env.EXPO_PUBLIC_API_BASE_URL = "https://test.invalid/path";
    jest.resetModules();
    expect(require("@/constants/config").PRIVATE_PHOTO_ERASURE_ENABLED).toBe(false);
  });
});
