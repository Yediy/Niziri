import React from "react";
import { Linking, Platform, View } from "react-native";

import { Button } from "@/components/button";
import { ErasureRequest } from "@/components/erasure-request";
import { ACCOUNT_DELETION_URL, PRIVATE_PHOTO_ERASURE_ENABLED } from "@/constants/config";
import { serverAllowsErasure } from "@/privacy/erasure-flow";
import { useConsentQuery } from "@/query/use-consent";

function PrivateDeletionControls() {
  const consent = useConsentQuery({ enabled: true });
  return (
    <View style={{ gap: 12 }}>
      <Button label="Account or photo deletion help" variant="secondary" onPress={() => Linking.openURL(ACCOUNT_DELETION_URL)} />
      {!consent.isError && serverAllowsErasure(consent.data) ? <ErasureRequest /> : null}
    </View>
  );
}

// An account is created before the skin profile is finished. A private
// photo tester must not have to supply more skin data to request deletion.
export function OnboardingErasure() {
  return PRIVATE_PHOTO_ERASURE_ENABLED &&
    (Platform.OS === "ios" || Platform.OS === "android")
    ? <PrivateDeletionControls /> : null;
}
