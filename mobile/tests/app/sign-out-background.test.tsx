import { act, render, screen } from "@testing-library/react-native";
import React from "react";
import { AppState, type AppStateStatus, Platform, Text as MockText } from "react-native";

import AppLayout from "@app/(app)/_layout";
import { ThemeProvider } from "@/theme/theme-provider";

jest.mock("expo-router", () => ({
  Redirect: ({ href }: { href: string }) => <MockText>{href}</MockText>,
  Stack: () => <MockText>Private stack</MockText>,
}));

let mockRoute = "app";
jest.mock("@/hooks/use-bootstrap-route", () => ({
  useBootstrapRoute: () => ({ route: mockRoute }),
}));

const welcome = "/(public)/welcome";
const savedPlatform = Platform.OS;
const savedAppState = AppState.currentState;
let listener: (state: AppStateStatus) => void;
let frames: Map<number, FrameRequestCallback>;

function appState(next: AppStateStatus) {
  AppState.currentState = next;
  listener(next);
}

function flushFrames() {
  const callbacks = [...frames.values()];
  frames.clear();
  callbacks.forEach((fn) => fn(0));
}

beforeEach(() => {
  Platform.OS = "android";
  AppState.currentState = "active";
  mockRoute = "app";
  frames = new Map();
  let nextFrame = 0;
  jest.spyOn(global, "requestAnimationFrame").mockImplementation((fn) => {
    frames.set(++nextFrame, fn);
    return nextFrame;
  });
  jest.spyOn(global, "cancelAnimationFrame").mockImplementation((frame) => {
    if (frame != null) frames.delete(frame);
  });
  jest.spyOn(AppState, "addEventListener").mockClear().mockImplementation((_type, handler) => {
    listener = handler as (state: AppStateStatus) => void;
    return { remove: jest.fn() };
  });
});

afterEach(() => {
  Platform.OS = savedPlatform;
  AppState.currentState = savedAppState;
  jest.restoreAllMocks();
});

it("hides private content on sign-out even when Android is already in the background", async () => {
  const { rerender } = await render(<AppLayout />, { wrapper: ThemeProvider });
  expect(screen.getByText("Private stack")).toBeTruthy();
  AppState.currentState = "background";
  mockRoute = "public";
  await rerender(<AppLayout />);
  expect(screen.queryByText("Private stack")).toBeNull();
  expect(screen.queryByText(welcome)).toBeNull();
  expect(screen.getByText("Opening Niziri…")).toBeTruthy();
  await act(() => appState("active"));
  expect(screen.queryByText(welcome)).toBeNull();
  await act(flushFrames);
  expect(screen.getByText(welcome)).toBeTruthy();
});

it("cancels pending navigation when Home is pressed before the next frame", async () => {
  mockRoute = "public";
  await render(<AppLayout />, { wrapper: ThemeProvider });
  expect(frames.size).toBe(1);
  await act(() => appState("background"));
  await act(flushFrames);
  expect(screen.queryByText(welcome)).toBeNull();
  expect(screen.queryByText("Private stack")).toBeNull();
  await act(() => appState("active"));
  await act(flushFrames);
  expect(screen.getByText(welcome)).toBeTruthy();
});

it("goes directly to the welcome screen on iOS, without Android lifecycle gating", async () => {
  Platform.OS = "ios";
  AppState.currentState = "background";
  mockRoute = "public";
  await render(<AppLayout />, { wrapper: ThemeProvider });
  expect(screen.getByText(welcome)).toBeTruthy();
  expect(AppState.addEventListener).not.toHaveBeenCalled();
});
