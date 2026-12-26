import { useRouter } from "expo-router";
import React, { useState } from "react";
import { Alert, Linking, Platform, Text, View } from "react-native";

import { useDeleteAccountMutation, useSignOutMutation } from "@/auth/use-auth-actions";
import { Button } from "@/components/button";
import { ErasureRequest } from "@/components/erasure-request";
import { serverAllowsErasure } from "@/privacy/erasure-flow";
import { ErrorState } from "@/components/error-state";
import { Screen } from "@/components/screen";
import {
  ACCOUNT_DELETION_URL,
  APP_VERSION,
  PHOTO_ANALYSIS_ENABLED,
  PRIVATE_PHOTO_ERASURE_ENABLED,
  PRIVACY_POLICY_URL,
  SUPPORT_URL,
  TERMS_URL,
} from "@/constants/config";
import { useConsentQuery, useWithdrawConsentMutation } from "@/query/use-consent";
import { useTheme } from "@/theme/theme-provider";

export default function Settings() {
  const theme = useTheme();
  const router = useRouter();
  const signOut = useSignOutMutation();
  const [erasureBusy, setErasureBusy] = useState(false);
  const deleteAccount = useDeleteAccountMutation();
  const consentQuery = useConsentQuery({ enabled: true });
  const withdrawConsent = useWithdrawConsentMutation();
  const photoConsent = consentQuery.data?.required_policy_version === "2.0";
  const privateErasure = PRIVATE_PHOTO_ERASURE_ENABLED &&
    (Platform.OS === "ios" || Platform.OS === "android") &&
    !consentQuery.isError && serverAllowsErasure(consentQuery.data);
  const accountOnly = !PHOTO_ANALYSIS_ENABLED && consentQuery.data?.required_policy_version === "1.0";

  function confirmDelete() {
    Alert.alert(
      "Delete account",
      "This sends a deletion request to the service. If the service accepts it, you will be signed out here. For photos, prior analyses, or confirmation that all data was erased, use the deletion page.",
      [
        { text: "Cancel", style: "cancel" },
        { text: "Delete", style: "destructive", onPress: () => deleteAccount.mutate() },
      ],
    );
  }

  function confirmWithdrawConsent() {
    Alert.alert(
      "Withdraw consent",
      "This stops future face-photo processing until you consent again. It is not a deletion request. Use the account or photo deletion link to request deletion.",
      [
        { text: "Cancel", style: "cancel" },
        { text: "Withdraw", style: "destructive", onPress: () => withdrawConsent.mutate() },
      ],
    );
  }

  return (
    <Screen>
      <Text style={[theme.typography.title, { color: theme.colors.foreground }]}>Settings</Text>

      <Section>
        <Button label="Profile" variant="secondary" onPress={() => router.push("/(app)/profile")} />
        <Button label="Subscription" variant="secondary" onPress={() => router.push("/(app)/subscription")} />
      </Section>

      <Section title="Privacy">
        <Text style={[theme.typography.body, { color: theme.colors.muted }]}>
          Face-photo consent:{" "}
          {photoConsent && consentQuery.data?.has_valid_consent ? "Granted" : "Not granted"}
        </Text>
        {photoConsent && consentQuery.data?.has_valid_consent ? (
          <Button
            label="Withdraw consent"
            variant="secondary"
            onPress={confirmWithdrawConsent}
            loading={withdrawConsent.isPending}
          />
        ) : null}
        {withdrawConsent.isError ? <ErrorState error={withdrawConsent.error} /> : null}
      </Section>

      <Section title="Legal & support">
        <Button label="Privacy policy" variant="secondary" onPress={() => Linking.openURL(PRIVACY_POLICY_URL)} />
        <Button label="Terms of service" variant="secondary" onPress={() => Linking.openURL(TERMS_URL)} />
        <Button label="Support" variant="secondary" onPress={() => Linking.openURL(SUPPORT_URL)} />
        <Button label="Request account or photo deletion" variant="secondary" onPress={() => Linking.openURL(ACCOUNT_DELETION_URL)} />
      </Section>

      <Section>
        <Button label="Sign out" variant="secondary" onPress={() => signOut.mutate()} loading={signOut.isPending} disabled={erasureBusy} />
      </Section>

      {privateErasure ? <Section><ErasureRequest disabled={signOut.isPending} onBusyChange={setErasureBusy} /></Section> : null}
      {accountOnly ? (
        <Section>
          <Button label="Delete account" variant="danger" onPress={confirmDelete} loading={deleteAccount.isPending} />
          {deleteAccount.isError ? <ErrorState error={deleteAccount.error} /> : null}
        </Section>
      ) : null}

      <Text style={[theme.typography.caption, { color: theme.colors.muted, textAlign: "center" }]}>
        Brandon Gantt operating as Niziri · Adults 18+ · Version {APP_VERSION}
      </Text>
    </Screen>
  );
}

function Section({ title, children }: { title?: string; children: React.ReactNode }) {
  const theme = useTheme();
  return (
    <View style={{ gap: 8 }}>
      {title ? <Text style={[theme.typography.label, { color: theme.colors.muted }]}>{title}</Text> : null}
      {children}
    </View>
  );
}
