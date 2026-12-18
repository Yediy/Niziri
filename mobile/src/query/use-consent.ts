import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { getConsentStatus, grantConsent, withdrawConsent } from "@/api/consent-api";
import type { ConsentGrantInput } from "@/api/types";

import { queryKeys } from "./keys";

export function useConsentQuery(options: { enabled: boolean }) {
  return useQuery({
    queryKey: queryKeys.consent,
    queryFn: getConsentStatus,
    enabled: options.enabled,
  });
}

export function useGrantConsentMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: ConsentGrantInput) => grantConsent(input),
    onSuccess: async () => {
      // The next route is chosen from the server's saved state. Refresh even if
      // the bootstrap query has no mounted observer on this wizard screen.
      await queryClient.cancelQueries({ queryKey: queryKeys.consent, exact: true });
      await queryClient.invalidateQueries({
        queryKey: queryKeys.consent,
        exact: true,
        refetchType: "all",
      });
    },
  });
}

export function useWithdrawConsentMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => withdrawConsent(),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.consent });
    },
  });
}
