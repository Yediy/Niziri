import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react-native";
import React from "react";

import { resolveBootstrapRoute } from "@/navigation/bootstrap-route";
import { useProfileQuery, useUpdateProfileMutation } from "@/profile/queries";
import { queryKeys } from "@/query/keys";
import { useConsentQuery, useGrantConsentMutation } from "@/query/use-consent";
import type { ConsentStatus, Profile, ProfileUpdateInput } from "@/types/domain";

const mockReadConsent = jest.fn();
const mockGrantConsent = jest.fn();
const mockReadProfile = jest.fn();
const mockUpdateProfile = jest.fn();
jest.mock("@/api/consent-api", () => ({
  getConsentStatus: () => mockReadConsent(),
  grantConsent: () => mockGrantConsent(),
}));
jest.mock("@/api/profile-api", () => ({
  getProfile: () => mockReadProfile(),
  updateProfile: () => mockUpdateProfile(),
}));

let client: QueryClient;
const consent: ConsentStatus = {
  consent_type: "facial_analysis", required_policy_version: "v-test", has_valid_consent: false,
};
const form: ProfileUpdateInput = {
  has_sensitive_skin: true, experience_level: "intermediate", max_routine_steps: 10,
  is_pregnant: false, is_nursing: false, allergies: [], avoid_ingredients: [], skin_goals: [],
};
const profile: Profile = { ...form, profile_set: false };

function wrapper({ children }: { children: React.ReactNode }) {
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function currentRoute() {
  const gate = <T,>(key: readonly unknown[]) => ({
    data: client.getQueryData<T>(key), isError: client.getQueryState(key)?.status === "error",
  });
  return resolveBootstrapRoute({
    session: { status: "AUTHENTICATED" },
    consent: gate<ConsentStatus>(queryKeys.consent),
    profile: gate<Profile>(queryKeys.profile),
  });
}

function deferred<T>() {
  let finish!: (value: T) => void;
  const promise = new Promise<T>((resolve) => { finish = resolve; });
  return { promise, finish };
}

beforeEach(async () => {
  jest.resetAllMocks();
  client = new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: 30_000, gcTime: Infinity },
      mutations: { retry: false, gcTime: Infinity },
    },
  });
  mockReadConsent.mockResolvedValue(consent);
  mockReadProfile.mockResolvedValue(profile);
  const boot = await renderHook(() => {
    useConsentQuery({ enabled: true });
    useProfileQuery({ enabled: true });
  }, { wrapper });
  await waitFor(() => expect(currentRoute()).toBe("onboarding-consent"));
  await boot.unmount(); // the bootstrap route is no longer observing either query
});

afterEach(() => client.clear());

it("waits for each saved result before going from consent to profile to home", async () => {
  const readsConsent = deferred<ConsentStatus>();
  mockReadConsent.mockReturnValueOnce(readsConsent.promise);
  mockGrantConsent.mockResolvedValue({ id: "fake", granted_at: "" });
  const mutations = await renderHook(() => ({
    consent: useGrantConsentMutation(), profile: useUpdateProfileMutation(),
  }), { wrapper });
  const next = jest.fn(() => currentRoute());
  await act(() => {
    mutations.result.current.consent.mutate(
      { policy_version: "v-test", purpose: "facial skin analysis" },
      { onSuccess: next },
    );
  });
  await waitFor(() => expect(mockReadConsent).toHaveBeenCalledTimes(2));
  expect(next).not.toHaveBeenCalled();
  await act(() => readsConsent.finish({ ...consent, has_valid_consent: true }));
  await waitFor(() => expect(next).toHaveLastReturnedWith("onboarding-profile"));

  const readsProfile = deferred<Profile>();
  mockReadProfile.mockReturnValueOnce(readsProfile.promise);
  mockUpdateProfile.mockResolvedValue({ detail: "Profile updated" });
  await act(() => {
    mutations.result.current.profile.mutate(form, { onSuccess: next });
  });
  await waitFor(() => expect(mockReadProfile).toHaveBeenCalledTimes(2));
  expect(next).toHaveBeenCalledTimes(1);
  await act(() => readsProfile.finish({ ...form, profile_set: true }));
  await waitFor(() => expect(next).toHaveLastReturnedWith("app"));
  expect(next).toHaveBeenCalledTimes(2);
  await mutations.unmount();
});

it("shows reconnect instead of reopening the wizard when the post-save check fails", async () => {
  mockGrantConsent.mockResolvedValue({ id: "fake", granted_at: "" });
  mockReadConsent.mockRejectedValueOnce(new Error("offline"));
  const mutation = await renderHook(useGrantConsentMutation, { wrapper });
  const next = jest.fn(() => currentRoute());
  await act(() => {
    mutation.result.current.mutate(
      { policy_version: "v-test", purpose: "facial skin analysis" },
      { onSuccess: next },
    );
  });
  await waitFor(() => expect(next).toHaveLastReturnedWith("bootstrap-error"));
  await mutation.unmount();
});
