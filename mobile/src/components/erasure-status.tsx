import React, { useEffect, useRef, useState } from "react";
import { Alert, Text, View } from "react-native";

import { Button } from "@/components/button";
import { erasureFlow, erasureReceiptStorage } from "@/privacy/erasure-singleton";
import { useTheme } from "@/theme/theme-provider";

const copy = {
  pending: "Deletion accepted. Account access is disabled. Cleanup is still pending.",
  complete: "The service confirmed deletion is complete. Recovery-only backups expire under the stated retention policy.",
  unconfirmed: "No deletion confirmation is available yet. This does not mean deletion is complete or cancelled. Check again later or use the deletion request page.",
  unavailable: "Status could not be retrieved. Try again later; the saved request remains on this device.",
};

export function ErasureStatusCard() {
  const theme = useTheme();
  const [present, setPresent] = useState(false);
  const [message, setMessage] = useState<keyof typeof copy | null>(null);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);

  useEffect(() => {
    let active = true;
    erasureReceiptStorage.get().then((receipt) => {
      if (active) setPresent(receipt !== null);
    }).catch(() => {
      if (active) {
        setPresent(true);
        setMessage("unavailable");
      }
    });
    return () => { active = false; };
  }, []);

  async function check() {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    try {
      const status = await erasureFlow.checkSavedStatus();
      if (status === null) setPresent(false);
      else setMessage(status);
    } catch {
      setMessage("unavailable");
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  function removeTracking() {
    Alert.alert(
      "Remove the saved deletion status?",
      "This only forgets the private tracking credential on this device. It does not cancel a deletion or confirm that it finished.",
      [
        { text: "Cancel", style: "cancel" },
        {
          text: "Remove tracking",
          style: "destructive",
          onPress: () => {
            erasureReceiptStorage.clear().then(() => {
              setPresent(false);
              setMessage(null);
            }).catch(() => setMessage("unavailable"));
          },
        },
      ],
    );
  }

  if (!present) return null;
  return (
    <View style={{ gap: 8 }}>
      <Text style={[theme.typography.subtitle, { color: theme.colors.foreground }]}>Saved deletion request</Text>
      <Button label="Check deletion status" variant="secondary" onPress={check} loading={busy} />
      {message ? <Text accessibilityLiveRegion="polite" style={[theme.typography.body, { color: theme.colors.muted }]}>{copy[message]}</Text> : null}
      <Button label="Remove saved tracking" variant="secondary" onPress={removeTracking} disabled={busy} />
    </View>
  );
}
