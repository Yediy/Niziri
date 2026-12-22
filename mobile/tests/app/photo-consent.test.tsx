import { fireEvent, render, screen } from "@testing-library/react-native";
import React from "react";

import { PhotoConsent } from "@/components/photo-consent";
import { ThemeProvider } from "@/theme/theme-provider";

const mockGrant = jest.fn();
const mockReplace = jest.fn();
jest.mock("expo-router", () => ({ useRouter: () => ({ replace: mockReplace }) }));
jest.mock("@/query/use-consent", () => ({
  useGrantConsentMutation: () => ({ mutate: mockGrant }),
}));

beforeEach(() => {
  mockGrant.mockClear();
  mockReplace.mockClear();
});

it("accepts only explicit adult confirmation and version 2.0 consent", async () => {
  await render(<ThemeProvider><PhotoConsent /></ThemeProvider>);
  const submit = screen.getByRole("button", { name: "I consent to face-photo processing" });
  expect(submit).toBeDisabled();
  expect(mockGrant).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByRole("checkbox", { name: "I confirm that I am 18 or older" }));
  await fireEvent.press(submit);
  expect(mockGrant).toHaveBeenCalledWith({
    consent_type: "facial_analysis",
    policy_version: "2.0",
    purpose: "facial skin analysis",
    age_18_or_older: true,
  });
});

it("lets users decline and return to their account without granting consent", async () => {
  await render(<ThemeProvider><PhotoConsent /></ThemeProvider>);
  await fireEvent.press(screen.getByRole("button", { name: "Not now" }));
  expect(mockGrant).not.toHaveBeenCalled();
  expect(mockReplace).toHaveBeenCalledWith("/(app)/home");
});
