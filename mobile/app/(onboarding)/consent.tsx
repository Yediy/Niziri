import { useRouter } from "expo-router";
import React from "react";
import { Text } from "react-native";

import { Button } from "@/components/button";
import { ErrorState } from "@/components/error-state";
import { LoadingState } from "@/components/loading-state";
import { PolicyLinks } from "@/components/policy-links";
import { OnboardingErasure } from "@/components/onboarding-erasure";
import { Screen } from "@/components/screen";
import { useConsentQuery, useGrantConsentMutation } from "@/query/use-consent";
import { useTheme } from "@/theme/theme-provider";

export default function Consent() {
  const theme = useTheme();
  const router = useRouter();
  const consentQuery = useConsentQuery({ enabled: true });
  const grantConsent = useGrantConsentMutation();

  if (consentQuery.isError) {
    return <ErrorState error={consentQuery.error} onRetry={() => consentQuery.refetch()} />;
  }
  if (!consentQuery.data) {
    return <LoadingState label="Loading…" />;
  }

  const policyVersion = consentQuery.data.required_policy_version;
  if (policyVersion !== "1" && policyVersion !== "1.0") {
    return <Screen><Text>Account setup is paused because this app does not recognize the policy version.</Text></Screen>;
  }

  function handleAgree() {
    grantConsent.mutate(
      { policy_version: policyVersion, purpose: "facial skin analysis" },
      { onSuccess: () => router.replace("/") },
    );
  }

  return (
    <Screen>
      <Text style={[theme.typography.title, { color: theme.colors.foreground }]}>Before we continue</Text>

      <Text style={[theme.typography.body, { color: theme.colors.foreground }]}>
        Brandon Gantt operates Niziri. Niziri is for adults 18 and older. This step is for account setup only.
        It does not authorize face-photo uploads or analysis.
      </Text>
      <PolicyLinks />

      <Button label="I understand and agree" onPress={handleAgree} loading={grantConsent.isPending} />
      {grantConsent.isError ? <ErrorState error={grantConsent.error} onRetry={handleAgree} /> : null}
      <OnboardingErasure />
    </Screen>
  );
}
