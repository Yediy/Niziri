import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, act, waitFor } from "@testing-library/react-native";
import React from "react";
import { SessionProvider, useSession } from "@/auth/session-context";

const mockClear = jest.fn();
const mockSetTokens = jest.fn();
const mockSettleRefresh = jest.fn();
const mockLogin = jest.fn();
const mockLogout = jest.fn();
const mockLegacyDelete = jest.fn();
jest.mock("@/auth/auth-client-singleton", () => ({
  tokenStorage: {
    hasStoredCredentials: async () => true,
    clear: () => mockClear(),
    setTokenPair: (...args: unknown[]) => mockSetTokens(...args),
  },
  settlePendingRefresh: () => mockSettleRefresh(),
  setSessionInvalidListener: jest.fn(),
}));
jest.mock("@/api/auth-api", () => ({
  login: (...args: unknown[]) => mockLogin(...args),
  logout: (...args: unknown[]) => mockLogout(...args),
  deleteAccount: (...args: unknown[]) => mockLegacyDelete(...args),
}));

beforeEach(() => jest.clearAllMocks());

async function setup() {
  const queryClient = new QueryClient();
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={queryClient}><SessionProvider>{children}</SessionProvider></QueryClientProvider>
  );
  const hook = await renderHook(() => useSession(), { wrapper });
  await waitFor(() => expect(hook.result.current.state.status).toBe("AUTHENTICATED"));
  return { ...hook, queryClient };
}

it("accepted erasure drains prior refresh and removes local auth/query state without legacy delete or logout", async () => {
  const { result, queryClient } = await setup();
  queryClient.setQueryData(["private"], "sensitive in-memory data");
  const originalRevision = result.current.getSessionRevision();
  await act(() => result.current.endErasedSession(originalRevision));
  expect(mockSettleRefresh).toHaveBeenCalledTimes(1);
  expect(mockClear).toHaveBeenCalledTimes(1);
  expect(result.current.state.status).toBe("SIGNED_OUT");
  expect(queryClient.getQueryData(["private"])).toBeUndefined();
  expect(mockLogout).not.toHaveBeenCalled();
  expect(mockLegacyDelete).not.toHaveBeenCalled();
});

it("a late receipt result cannot remove a newly signed-in account's tokens", async () => {
  const { result } = await setup();
  const prior = result.current.getSessionRevision();
  mockLogin.mockResolvedValue({ access_token: "new", refresh_token: "new" });
  await act(() => result.current.signIn("different@example.invalid", "another-password"));
  await act(() => result.current.endErasedSession(prior));
  expect(mockClear).not.toHaveBeenCalled();
  expect(result.current.state.status).toBe("AUTHENTICATED");
});
