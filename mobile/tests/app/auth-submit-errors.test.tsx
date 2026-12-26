import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react-native";
import React from "react";

import SignIn from "@app/(public)/sign-in";
import SignUp from "@app/(public)/sign-up";
import { ApiError } from "@/api/errors";
import { ThemeProvider } from "@/theme/theme-provider";

jest.mock("expo-router", () => ({
  useRouter: () => ({ back: jest.fn(), push: jest.fn() }),
}));

const mockSignIn = jest.fn();
const mockSignUp = jest.fn();
jest.mock("@/auth/session-context", () => ({
  useSession: () => ({ signIn: mockSignIn, signUp: mockSignUp }),
}));


async function renderAndSubmit(ui: React.ReactElement, button: string, confirmAdult = false) {
  const queryClient = new QueryClient({ defaultOptions: { mutations: { retry: false, gcTime: Infinity } } });
  await render(
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>
    </ThemeProvider>,
  );
  await fireEvent.changeText(screen.getByLabelText("Email"), "tester@example.com");
  await fireEvent.changeText(screen.getByLabelText("Password"), "test-placeholder-password");
  if (confirmAdult) {
    expect(screen.getByRole("button", { name: button })).toBeDisabled();
    await fireEvent.press(screen.getByRole("checkbox", { name: "I confirm that I am 18 or older" }));
    expect(screen.getByRole("button", { name: button })).toBeDisabled();
    await fireEvent.press(screen.getByRole("checkbox", { name: "I agree to the Terms of Service" }));
    expect(screen.getByRole("button", { name: button })).toBeDisabled();
    await fireEvent.press(screen.getByRole("checkbox", { name: "I acknowledge the Privacy Policy" }));
  }
  await fireEvent.press(screen.getByRole("button", { name: button }));
}

beforeEach(() => {
  mockSignIn.mockReset();
  mockSignUp.mockReset();
});

it("shows a recoverable error when login succeeds but local session saving throws", async () => {
  mockSignIn.mockRejectedValueOnce(new Error("Internal secure storage diagnostic"));
  await renderAndSubmit(<SignIn />, "Sign in");
  expect(await screen.findByText("Sign-in didn’t finish. Please try again.")).toBeTruthy();
  expect(screen.queryByText(/Internal secure storage/)).toBeNull();
  expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled();
});

it("directs a user back to sign-in if setup may have created the account", async () => {
  mockSignUp.mockRejectedValueOnce(new Error("Internal token storage diagnostic"));
  await renderAndSubmit(<SignUp />, "Create account", true);
  expect(await screen.findByText("Account setup didn’t finish. If you already created the account, try signing in.")).toBeTruthy();
  expect(screen.queryByText(/Internal token storage/)).toBeNull();
  expect(screen.getByRole("button", { name: "Create account" })).toBeEnabled();
});

it("keeps the incorrect-password message for an API rejection", async () => {
  mockSignIn.mockRejectedValueOnce(new ApiError({
    status: 401, code: "UNAUTHORIZED", message: "generic unauthorized", retryable: false,
  }));
  await renderAndSubmit(<SignIn />, "Sign in");
  expect(await screen.findByText("Incorrect email or password.")).toBeTruthy();
});
