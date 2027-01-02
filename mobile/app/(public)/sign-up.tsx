import { useRouter } from "expo-router";
import React, { useState } from "react";
import { Text } from "react-native";

import { ApiError } from "@/api/errors";
import { useSignUpMutation } from "@/auth/use-auth-actions";
import { AdultConfirmation, ConfirmationCheckbox } from "@/components/adult-confirmation";
import { PolicyLinks } from "@/components/policy-links";
import { PHOTO_ANALYSIS_ENABLED } from "@/constants/config";
import { Button } from "@/components/button";
import { Screen } from "@/components/screen";
import { TextField } from "@/components/text-field";
import { useTheme } from "@/theme/theme-provider";

const MIN_PASSWORD_LENGTH = 8;

export default function SignUp() {
  const theme = useTheme();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [adult, setAdult] = useState(false);
  const [acceptedTerms, setAcceptedTerms] = useState(false);
  const [acknowledgedPrivacy, setAcknowledgedPrivacy] = useState(false);
  const signUp = useSignUpMutation();

  const passwordTooShort = password.length > 0 && password.length < MIN_PASSWORD_LENGTH;

  function handleSubmit() {
    if (!adult || !acceptedTerms || !acknowledgedPrivacy || passwordTooShort) return;
    signUp.mutate({ email, password, ...(PHOTO_ANALYSIS_ENABLED ? { acknowledgments: { age_18_or_older: true, accepted_terms_version: "2.0", acknowledged_privacy_version: "2.0" } } : {}) });
  }

  const errorMessage =
    signUp.error instanceof ApiError
      ? signUp.error.status === 409
        ? "An account with this email already exists."
        : signUp.error.message
      : signUp.isError
        ? "Account setup didn’t finish. If you already created the account, try signing in."
        : undefined;

  return (
    <Screen>
      <Text style={[theme.typography.title, { color: theme.colors.foreground }]}>Create your account</Text>
      <TextField
        label="Email"
        value={email}
        onChangeText={setEmail}
        autoCapitalize="none"
        autoComplete="email"
        keyboardType="email-address"
        textContentType="emailAddress"
        error={errorMessage}
      />
      <TextField
        label="Password"
        value={password}
        onChangeText={setPassword}
        secureTextEntry
        autoCapitalize="none"
        textContentType="newPassword"
        hint={`At least ${MIN_PASSWORD_LENGTH} characters.`}
        error={passwordTooShort ? `Password must be at least ${MIN_PASSWORD_LENGTH} characters.` : undefined}
      />
      <Text style={[theme.typography.body, { color: theme.colors.foreground }]}>Brandon Gantt operates Niziri. Niziri is for adults 18 and older.</Text>
      <PolicyLinks />
      <ConfirmationCheckbox label="I agree to the Terms of Service" checked={acceptedTerms} onChange={setAcceptedTerms} />
      <ConfirmationCheckbox label="I acknowledge the Privacy Policy" checked={acknowledgedPrivacy} onChange={setAcknowledgedPrivacy} />
      <AdultConfirmation checked={adult} onChange={setAdult} />
      <Button
        label="Create account"
        onPress={handleSubmit}
        loading={signUp.isPending}
        disabled={!adult || !acceptedTerms || !acknowledgedPrivacy || !email || !password || passwordTooShort}
      />
      <Button label="Back" onPress={() => router.back()} variant="secondary" />
    </Screen>
  );
}
