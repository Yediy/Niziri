import { useRouter } from "expo-router";
import React, { useState } from "react";
import { Text } from "react-native";

import { AdultConfirmation } from "@/components/adult-confirmation";
import { Button } from "@/components/button";
import { ErrorState } from "@/components/error-state";
import { PolicyLinks } from "@/components/policy-links";
import { Screen } from "@/components/screen";
import { useGrantConsentMutation } from "@/query/use-consent";
import { useTheme } from "@/theme/theme-provider";

// Mounted by the analysis layout only after the private build and server
// both confirm that the supported 2.0 flow is available.
export function PhotoConsent() {
  const router = useRouter();
  const theme = useTheme();
  const grant = useGrantConsentMutation();
  const [adult, setAdult] = useState(false);
  const body = [theme.typography.body, { color: theme.colors.foreground }];

  function confirm() {
    if (!adult) return;
    grant.mutate({
      consent_type: "facial_analysis",
      policy_version: "2.0",
      purpose: "facial skin analysis",
      age_18_or_older: true,
    });
  }

  return (
    <Screen>
      <Text style={[theme.typography.title, { color: theme.colors.foreground }]}>Optional face-photo consent</Text>
      <Text style={body}>
        Brandon Gantt operates Niziri. If you choose to upload a face photo, Niziri sends it to its Railway backend
        and stores it temporarily in private Cloudflare R2 storage. Niziri uses facial landmarks and geometry to
        estimate visible skin traits and offer skincare guidance. This is not a medical diagnosis.
      </Text>
      <Text style={body}>
        Niziri does not use these photos to identify you, train models, sell data, or target advertising. Raw photos
        are scheduled for removal when analysis finishes, with a one-hour cleanup target and a 24-hour storage
        lifecycle safeguard. These are not guaranteed deletion times. Review the privacy policy for details,
        including the separate 30-day recovery backup policy.
      </Text>
      <Text style={body}>
        Face-photo consent is optional and separate from account setup. You can keep using your account without it
        and withdraw later in Settings. To request deletion of photos or account data, use the account deletion page.
      </Text>
      <PolicyLinks />
      <AdultConfirmation checked={adult} onChange={setAdult} />
      <Button label="I consent to face-photo processing" disabled={!adult} onPress={confirm} loading={grant.isPending} />
      <Button label="Not now" variant="secondary" onPress={() => router.replace("/(app)/home")} />
      {grant.isError ? <ErrorState error={grant.error} onRetry={confirm} /> : null}
    </Screen>
  );
}
