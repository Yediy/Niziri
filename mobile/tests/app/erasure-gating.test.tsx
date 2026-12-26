import React from "react";
import { render, screen } from "@testing-library/react-native";
import { Platform } from "react-native";
import { OnboardingErasure } from "@/components/onboarding-erasure";
import Settings from "@app/(app)/settings";
import { ThemeProvider } from "@/theme/theme-provider";

let mockBuildFlag = false;
let mockPhotoFlag = false;
let mockConsent: { required_policy_version: string; has_valid_consent: boolean; photo_account_erasure_available?: boolean };
jest.mock("expo-router", () => ({ useRouter: () => ({ push: jest.fn() }) }));
jest.mock("@/constants/config", () => ({
  get PRIVATE_PHOTO_ERASURE_ENABLED() { return mockBuildFlag; },
  get PHOTO_ANALYSIS_ENABLED() { return mockPhotoFlag; },
  PRIVACY_POLICY_URL: "https://test.invalid/privacy",
  TERMS_URL: "https://test.invalid/terms",
  SUPPORT_URL: "https://test.invalid/support",
  ACCOUNT_DELETION_URL: "https://test.invalid/delete",
  APP_VERSION: "test",
}));
jest.mock("@/auth/use-auth-actions", () => ({
  useSignOutMutation: () => ({ mutate: jest.fn() }),
  useDeleteAccountMutation: () => ({ mutate: jest.fn() }),
}));
jest.mock("@/query/use-consent", () => ({
  useConsentQuery: () => ({ data: mockConsent }),
  useWithdrawConsentMutation: () => ({ mutate: jest.fn() }),
}));
jest.mock("@/components/erasure-request", () => ({
  ErasureRequest: () => {
    const Native = jest.requireActual("react-native");
    return <Native.Text>Private erasure form</Native.Text>;
  },
}));

it("keeps the current account-only delete action and not the private photo erasure form", async () => {
  mockBuildFlag = false;
  mockPhotoFlag = false;
  mockConsent = { required_policy_version: "1.0", has_valid_consent: true };
  await render(<ThemeProvider><Settings /></ThemeProvider>);
  expect(screen.getByRole("button", { name: "Delete account" })).toBeTruthy();
  expect(screen.queryByText("Private erasure form")).toBeNull();
});

it("requires both build and true server capability; withdrawal is separate", async () => {
  mockBuildFlag = false;
  mockPhotoFlag = true;
  mockConsent = { required_policy_version: "2.0", has_valid_consent: true, photo_account_erasure_available: true };
  const { rerender } = await render(<ThemeProvider><Settings /></ThemeProvider>);
  expect(screen.queryByText("Private erasure form")).toBeNull();
  mockBuildFlag = true;
  mockConsent = { ...mockConsent, photo_account_erasure_available: undefined };
  await rerender(<ThemeProvider><Settings /></ThemeProvider>);
  expect(screen.queryByText("Private erasure form")).toBeNull();
  mockConsent.photo_account_erasure_available = true;
  await rerender(<ThemeProvider><Settings /></ThemeProvider>);
  expect(screen.getByText("Private erasure form")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Withdraw consent" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Delete account" })).toBeNull();
});

it.each(["ios", "android"] as const)("offers deletion before private onboarding is completed on %s", async (platform) => {
  const original = Platform.OS;
  try {
    Platform.OS = platform;
    mockBuildFlag = true;
    mockPhotoFlag = true;
    mockConsent = { required_policy_version: "2.0", has_valid_consent: false, photo_account_erasure_available: true };
    await render(<ThemeProvider><OnboardingErasure /></ThemeProvider>);
    expect(screen.getByText("Private erasure form")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Account or photo deletion help" })).toBeTruthy();
  } finally {
    Platform.OS = original;
  }
});
