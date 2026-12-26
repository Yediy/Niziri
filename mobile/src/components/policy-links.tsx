import React from "react";
import { Linking, View } from "react-native";

import { Button } from "@/components/button";
import { PRIVACY_POLICY_URL, TERMS_URL } from "@/constants/config";

export function PolicyLinks() {
  return (
    <View style={{ gap: 8 }}>
      <Button label="Privacy policy" variant="secondary" onPress={() => Linking.openURL(PRIVACY_POLICY_URL)} />
      <Button label="Terms of service" variant="secondary" onPress={() => Linking.openURL(TERMS_URL)} />
    </View>
  );
}
