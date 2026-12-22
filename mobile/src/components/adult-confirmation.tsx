import React from "react";
import { Pressable, Text } from "react-native";

import { useTheme } from "@/theme/theme-provider";

export function AdultConfirmation({ checked, onChange }: { checked: boolean; onChange: (checked: boolean) => void }) {
  const theme = useTheme();
  return (
    <Pressable
      accessibilityRole="checkbox"
      accessibilityLabel="I confirm that I am 18 or older"
      accessibilityState={{ checked }}
      onPress={() => onChange(!checked)}
      style={{ minHeight: 48, justifyContent: "center" }}
    >
      <Text style={[theme.typography.body, { color: theme.colors.foreground }]}>
        {checked ? "✓" : "☐"} I confirm that I am 18 or older
      </Text>
    </Pressable>
  );
}
