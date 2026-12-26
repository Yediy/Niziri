import React from "react";
import { Pressable, Text } from "react-native";

import { useTheme } from "@/theme/theme-provider";

export function AdultConfirmation({ checked, onChange }: { checked: boolean; onChange: (checked: boolean) => void }) {
  return <ConfirmationCheckbox label="I confirm that I am 18 or older" checked={checked} onChange={onChange} />;
}

export function ConfirmationCheckbox({ label, checked, onChange }: { label: string; checked: boolean; onChange: (checked: boolean) => void }) {
  const theme = useTheme();
  return (
    <Pressable
      accessibilityRole="checkbox"
      accessibilityLabel={label}
      accessibilityState={{ checked }}
      onPress={() => onChange(!checked)}
      style={{ minHeight: 48, justifyContent: "center" }}
    >
      <Text style={[theme.typography.body, { color: theme.colors.foreground }]}>
        {checked ? "✓" : "☐"} {label}
      </Text>
    </Pressable>
  );
}
