import { fireEvent, render, screen, waitFor } from "@testing-library/react-native";
import React from "react";
import { ErasureRequest } from "@/components/erasure-request";
import { ErasureStatusCard } from "@/components/erasure-status";
import { ThemeProvider } from "@/theme/theme-provider";

const mockRequest = jest.fn();
const mockCheck = jest.fn();
const mockReceiptGet = jest.fn();
const mockEndSession = jest.fn();
jest.mock("@/privacy/erasure-singleton", () => ({
  erasureFlow: { request: (...args: unknown[]) => mockRequest(...args), checkSavedStatus: () => mockCheck() },
  erasureReceiptStorage: { get: () => mockReceiptGet() },
}));
jest.mock("@/auth/session-context", () => ({
  useSession: () => ({ getSessionRevision: () => 5, endErasedSession: (revision: number) => mockEndSession(revision) }),
}));

beforeEach(() => {
  mockRequest.mockReset();
  mockCheck.mockReset();
  mockReceiptGet.mockReset();
  mockEndSession.mockReset();
});

it("requires password and separate irreversible-deletion acknowledgement before submission", async () => {
  mockRequest.mockResolvedValue("pending");
  await render(<ThemeProvider><ErasureRequest /></ThemeProvider>);
  const submit = screen.getByRole("button", { name: "Request permanent deletion" });
  expect(submit).toBeDisabled();
  await fireEvent.changeText(screen.getByLabelText("Confirm your password"), "private-demo-password");
  expect(submit).toBeDisabled();
  await fireEvent.press(screen.getByRole("checkbox", { name: "I understand this deletion cannot be undone" }));
  await fireEvent.press(submit);
  expect(mockRequest).toHaveBeenCalledWith("private-demo-password", expect.any(Function));
  await waitFor(() => expect(mockEndSession).toHaveBeenCalledWith(5));
  expect(screen.getByLabelText("Confirm your password")).toHaveProp("value", "");
});

it("does not sign out or falsely show deletion accepted when password confirmation fails", async () => {
  mockRequest.mockResolvedValue("wrong-password");
  await render(<ThemeProvider><ErasureRequest /></ThemeProvider>);
  await fireEvent.changeText(screen.getByLabelText("Confirm your password"), "wrong");
  await fireEvent.press(screen.getByRole("checkbox", { name: "I understand this deletion cannot be undone" }));
  await fireEvent.press(screen.getByRole("button", { name: "Request permanent deletion" }));
  await screen.findByText(/Password confirmation failed/);
  expect(mockEndSession).not.toHaveBeenCalled();
});

it("displays real pending and complete status after signed-out restart, never the secret", async () => {
  mockReceiptGet.mockResolvedValue({ ownerId: "owner", receipt: "secret-receipt" });
  mockCheck.mockResolvedValueOnce("pending").mockResolvedValueOnce("complete");
  await render(<ThemeProvider><ErasureStatusCard /></ThemeProvider>);
  const status = await screen.findByRole("button", { name: "Check deletion status" });
  await fireEvent.press(status);
  await screen.findByText(/Cleanup is still pending/);
  await fireEvent.press(status);
  await screen.findByText(/service confirmed deletion is complete/);
  expect(screen.queryByText("secret-receipt")).toBeNull();
});
