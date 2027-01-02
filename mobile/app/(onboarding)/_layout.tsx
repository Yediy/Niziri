import { Stack } from "expo-router";
import React from "react";

import { useSession } from "@/auth/session-context";
import { LoadingState } from "@/components/loading-state";
import { SignedOutRedirect } from "@/navigation/signed-out-redirect";
import { OnboardingFormProvider } from "@/profile/onboarding-form-context";

export default function OnboardingLayout() {
  const { state } = useSession();
  if (state.status === "UNKNOWN") return <LoadingState />;
  if (state.status === "SIGNED_OUT") return <SignedOutRedirect />;
  return (
    <OnboardingFormProvider>
      <Stack screenOptions={{ headerShown: false }} />
    </OnboardingFormProvider>
  );
}
