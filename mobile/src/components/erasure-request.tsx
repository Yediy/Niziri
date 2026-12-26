import React, { useRef, useState } from "react";
import { Text, View } from "react-native";

import { useSession } from "@/auth/session-context";
import { Button } from "@/components/button";
import { CheckboxRow } from "@/components/checkbox-row";
import { TextField } from "@/components/text-field";
import type { ErasureOutcome } from "@/privacy/erasure-flow";
import { erasureFlow } from "@/privacy/erasure-singleton";
import { useTheme } from "@/theme/theme-provider";

const notices: Partial<Record<ErasureOutcome, string>> = {
  "wrong-password": "Password confirmation failed. Your account was not deleted by this attempt.",
  "unsupported": "In-app deletion is unavailable on this service. Use the deletion request page instead.",
  "unconfirmed": "We could not confirm deletion. If a request was saved, you can check its status after sign-out. Otherwise reconnect and retry with your password.",
  "other-account": "This device has a saved deletion request for another account. Sign out to check or remove that status before starting another request.",
  "storage-error": "Secure deletion tracking could not be saved. No new request was sent. Use the deletion request page instead.",
};

export function ErasureRequest({ disabled = false, onBusyChange }: { disabled?: boolean; onBusyChange?: (value: boolean) => void } = {}) {
  const theme = useTheme();
  const session = useSession();
  const [password, setPassword] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const inFlight = useRef(false);

  async function handleSubmit() {
    if (disabled || inFlight.current || !confirmed || !password) return;
    const secret = password;
    // Don't retain the password on screen during the asynchronous call.
    setPassword("");
    setBusy(true);
    onBusyChange?.(true);
    setNotice(null);
    inFlight.current = true;
    const revision = session.getSessionRevision();
    try {
      const result = await erasureFlow.request(secret, () => session.getSessionRevision() === revision);
      if (result === "pending" || result === "complete") {
        // A definitive server result means the account is inaccessible;
        // the signed-out welcome surface has the securely saved receipt.
        await session.endErasedSession(revision);
      } else {
        setNotice(notices[result] ?? notices.unconfirmed!);
      }
    } finally {
      inFlight.current = false;
      setBusy(false);
      onBusyChange?.(false);
    }
  }

  return (
    <View style={{ gap: 10 }}>
      <Text style={[theme.typography.subtitle, { color: theme.colors.foreground }]}>Delete account and photo data</Text>
      <Text style={[theme.typography.body, { color: theme.colors.muted }]}>
        This requests permanent removal of your account, retained photos, analysis history and related records. Account access ends once accepted.
        Cleanup can remain pending; recovery-only backups follow the stated retention policy. This is not consent withdrawal.
      </Text>
      <TextField
        label="Confirm your password"
        value={password}
        onChangeText={setPassword}
        editable={!busy && !disabled}
        secureTextEntry
        autoCapitalize="none"
        autoCorrect={false}
        autoComplete="current-password"
      />
      <CheckboxRow
        label="I understand this deletion cannot be undone"
        checked={confirmed}
        onToggle={() => { if (!busy && !disabled) setConfirmed(!confirmed); }}
      />
      <Button
        label="Request permanent deletion"
        variant="danger"
        onPress={handleSubmit}
        loading={busy}
        disabled={disabled || !confirmed || password.length === 0}
      />
      {notice ? <Text accessibilityLiveRegion="polite" style={[theme.typography.body, { color: theme.colors.muted }]}>{notice}</Text> : null}
    </View>
  );
}
