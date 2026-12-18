import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, renderRouter, screen, waitFor } from "expo-router/testing-library";
import React from "react";

import Home from "../../app/(app)/home";
import AppLayout from "../../app/(app)/_layout";
import Consent from "../../app/(onboarding)/consent";
import Constraints from "../../app/(onboarding)/constraints";
import Goals from "../../app/(onboarding)/goals";
import OnboardingLayout from "../../app/(onboarding)/_layout";
import ProfileStep from "../../app/(onboarding)/profile";
import Index from "../../app/index";
import { ThemeProvider } from "@/theme/theme-provider";
import type { ProfileUpdateInput } from "@/types/domain";

let mockConsentSaved: boolean;
let mockProfileSaved: ProfileUpdateInput | undefined;
jest.mock("@/auth/session-context", () => ({
  useSession: () => ({ state: { status: "AUTHENTICATED" } }),
}));
jest.mock("@/api/consent-api", () => ({
  getConsentStatus: async () => ({
    consent_type: "facial_analysis", required_policy_version: "v-test",
    has_valid_consent: mockConsentSaved,
  }),
  grantConsent: async () => {
    mockConsentSaved = true;
    return { id: "fake", granted_at: "" };
  },
}));
jest.mock("@/api/profile-api", () => ({
  getProfile: async () => ({ ...mockProfileSaved, profile_set: !!mockProfileSaved }),
  updateProfile: async (input: ProfileUpdateInput) => {
    mockProfileSaved = input;
    return { detail: "Profile updated" };
  },
}));

it("continues through both reported screens and reopens at home after saving", async () => {
  mockConsentSaved = false;
  mockProfileSaved = undefined;
  function boot() {
    const client = new QueryClient({
      defaultOptions: {
        queries: { retry: false, staleTime: 30_000, gcTime: Infinity },
        mutations: { gcTime: Infinity },
      },
    });
    return {
      client,
      app: renderRouter({
        index: Index,
        "(onboarding)/_layout": OnboardingLayout,
        "(onboarding)/consent": Consent,
        "(onboarding)/profile": ProfileStep,
        "(onboarding)/goals": Goals,
        "(onboarding)/constraints": Constraints,
        "(app)/_layout": AppLayout,
        "(app)/home": Home,
      }, {
        initialUrl: "/",
        wrapper: ({ children }) => (
          <ThemeProvider><QueryClientProvider client={client}>{children}</QueryClientProvider></ThemeProvider>
        ),
      }),
    };
  }

  const first = boot();
  const firstRender = await first.app;
  await screen.findByText("Before we continue");
  await fireEvent.press(screen.getByRole("button", { name: "I understand and agree" }));
  await screen.findByText("Your skin, briefly");
  await fireEvent.press(screen.getByRole("button", { name: "Intermediate" }));
  await fireEvent.press(screen.getByRole("button", { name: "Continue" }));
  await screen.findByText("What are you hoping to work on?");
  await fireEvent.press(screen.getByRole("button", { name: "Continue" }));
  await screen.findByText("Anything we should avoid?");
  await fireEvent.press(screen.getByRole("button", { name: "Finish" }));
  await screen.findByText("Welcome back");
  expect(firstRender.getPathname()).toBe("/home");
  expect(mockProfileSaved).toMatchObject({ experience_level: "intermediate" });
  await firstRender.unmount();
  first.client.clear();

  const reopened = boot();
  const reopenedRender = await reopened.app;
  await screen.findByText("Welcome back");
  await waitFor(() => expect(reopenedRender.getPathname()).toBe("/home"));
  expect(screen.queryByText("Your skin, briefly")).toBeNull();
  await reopenedRender.unmount();
  reopened.client.clear();
  jest.useRealTimers();
});
