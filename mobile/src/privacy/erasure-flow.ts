import { ApiError } from "@/api/errors";
import type { ErasureStatus } from "@/api/erasure-api";
import type { ConsentStatus } from "@/types/domain";
import type { ErasureReceiptStorage } from "./erasure-receipt";

export type ErasureOutcome =
  | ErasureStatus
  | "unsupported"
  | "wrong-password"
  | "unconfirmed"
  | "other-account"
  | "storage-error";

export function serverAllowsErasure(consent: ConsentStatus | undefined): boolean {
  return consent?.required_policy_version === "2.0" && consent.photo_account_erasure_available === true;
}

type Dependencies = {
  storage: ErasureReceiptStorage;
  randomReceipt: () => Promise<string>;
  capture: () => Promise<{
    currentAccount: () => Promise<{ user_id: string }>;
    getConsent: () => Promise<ConsentStatus>;
    submit: (password: string, receipt: string) => Promise<ErasureStatus>;
  }>;
  lookup: (receipt: string) => Promise<ErasureStatus | "unconfirmed">;
};

export function createErasureFlow(deps: Dependencies) {
  let inFlight = false;
  return {
    async request(password: string, stillCurrent: () => boolean): Promise<ErasureOutcome> {
      if (inFlight) return "unconfirmed";
      inFlight = true;
      try {
        // Use a live authenticated capability, not only cached consent UI.
        const session = await deps.capture();
        if (!stillCurrent()) return "unconfirmed";
        const consent = await session.getConsent();
        if (!serverAllowsErasure(consent)) return "unsupported";
        const { user_id: ownerId } = await session.currentAccount();
        if (!stillCurrent()) return "unconfirmed";
        let saved;
        let fresh = false;
        try {
          saved = await deps.storage.get();
          if (saved && saved.ownerId !== ownerId) return "other-account";
          if (!saved) {
            saved = { ownerId, receipt: await deps.randomReceipt() };
            await deps.storage.set(saved); // Durable BEFORE sending any deletion request.
            fresh = true;
          }
        } catch {
          return "storage-error";
        }
        if (!fresh) {
          // Never generate a second receipt for an ambiguous prior attempt.
          const prior = await deps.lookup(saved.receipt);
          if (prior !== "unconfirmed") return prior;
        }
        if (!stillCurrent()) {
          if (fresh) await deps.storage.clear().catch(() => undefined);
          return "unconfirmed";
        }
        try {
          return await session.submit(password, saved.receipt);
        } catch (err) {
          // A definite rejection of a fresh request means there's nothing to track.
          // The previous ambiguous attempt, if any, is retained.
          if (err instanceof ApiError && [403, 404, 422, 429].includes(err.status ?? 0)) {
            if (fresh) await deps.storage.clear().catch(() => undefined);
            return err.status === 403 ? "wrong-password" :
              err.status === 404 ? "unsupported" : "unconfirmed";
          }
          // A timeout, 5xx or malformed success can hide a committed request.
          // Recover by status only; no automatic repeat POST.
          return await deps.lookup(saved.receipt).catch(() => "unconfirmed");
        }
      } catch {
        return "unconfirmed";
      } finally {
        inFlight = false;
      }
    },
    async checkSavedStatus(): Promise<ErasureStatus | "unconfirmed" | null> {
      const saved = await deps.storage.get();
      return saved ? deps.lookup(saved.receipt) : null;
    },
  };
}
