import { Stack, useRouter } from "expo-router";
import React from "react";
import { Text } from "react-native";

import { Button } from "@/components/button";
import { Screen } from "@/components/screen";
import { PHOTO_ANALYSIS_ENABLED } from "@/constants/config";
import { useTheme } from "@/theme/theme-provider";

/**
 * The (app) group's own layout already guarantees current
 * consent+profile before any (app)/* screen renders at all (section
 * 22/28). request_id identity is bound to each individual capture
 * attempt (src/analysis/capture-attempt.ts), not to this route
 * group's lifetime, so nothing here needs to be shared across screens
 * -- each screen reads/generates what it needs locally. If consent is
 * withdrawn or a new policy version is required mid-flow, that
 * surfaces as a 403 from POST /api/v2/analyses (never bypassed
 * client-side) and the capture screen routes back to onboarding-consent
 * from there -- see app/(app)/analysis/capture.tsx.
 */
export default function AnalysisLayout() {
  const router = useRouter();
  const theme = useTheme();
  if (!PHOTO_ANALYSIS_ENABLED) {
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
  return <Stack screenOptions={{ headerShown: false }} />;
}
