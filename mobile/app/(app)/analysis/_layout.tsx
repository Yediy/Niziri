import { Stack, useRouter } from "expo-router";
import React from "react";
import { Text } from "react-native";

import { Button } from "@/components/button";
import { Screen } from "@/components/screen";
import { PHOTO_ANALYSIS_ENABLED } from "@/constants/config";
import { ErrorState } from "@/components/error-state";
import { LoadingState } from "@/components/loading-state";
import { PhotoConsent } from "@/components/photo-consent";
import { useConsentQuery } from "@/query/use-consent";
import { useTheme } from "@/theme/theme-provider";

// All analysis routes, including direct links to capture, must pass through
// the same optional version-2 photo consent gate before using the camera.
export default function AnalysisLayout() {
  const router = useRouter();
  const theme = useTheme();
  const consent = useConsentQuery({ enabled: PHOTO_ANALYSIS_ENABLED });
  if (!PHOTO_ANALYSIS_ENABLED || (consent.data && consent.data.required_policy_version !== "2.0")) {
    return (
      <Screen>
        <Text style={[theme.typography.title, { color: theme.colors.foreground }]}>Scans are off in this beta</Text>
        <Text style={[theme.typography.body, { color: theme.colors.muted }]}>
          This build does not take or upload face photos.
        </Text>
        <Button label="Back to home" onPress={() => router.replace("/(app)/home")} />
      </Screen>
    );
  }
  if (consent.isError) return <ErrorState error={consent.error} onRetry={() => consent.refetch()} />;
  if (!consent.data) return <LoadingState label="Checking photo consent…" />;
  if (!consent.data.has_valid_consent) return <PhotoConsent />;
  return <Stack screenOptions={{ headerShown: false }} />;
}
