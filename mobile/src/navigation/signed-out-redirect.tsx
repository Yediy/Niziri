import { Redirect } from "expo-router";
import React, { useEffect, useState } from "react";
import { AppState, Platform } from "react-native";

import { LoadingState } from "@/components/loading-state";

/**
 * The private stack is already removed by the guard. Do not start the
 * public navigation transition against a paused Android activity.
 */
export function SignedOutRedirect() {
  const [ready, setReady] = useState(Platform.OS !== "android");

  useEffect(() => {
    if (Platform.OS !== "android") return;

    let frame: number | undefined;
    function sync() {
      if (frame !== undefined) cancelAnimationFrame(frame);
      frame = undefined;
      if (AppState.currentState !== "active") {
        setReady(false);
        return;
      }
      frame = requestAnimationFrame(() => {
        frame = undefined;
        setReady(AppState.currentState === "active");
      });
    }

    const subscription = AppState.addEventListener("change", sync);
    sync();
    return () => {
      subscription.remove();
      if (frame !== undefined) cancelAnimationFrame(frame);
    };
  }, []);

  if (!ready || (Platform.OS === "android" && AppState.currentState !== "active")) {
    return <LoadingState label="Opening Niziri…" />;
  }

  return <Redirect href="/(public)/welcome" />;
}
