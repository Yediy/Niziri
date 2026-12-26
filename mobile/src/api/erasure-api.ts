import type { ConsentStatus, MeResponse } from "@/types/domain";
import { tokenStorage } from "@/auth/auth-client-singleton";
import { request } from "./client";
import { ApiError, genericMessageFor } from "./errors";

export type ErasureStatus = "pending" | "complete";

function unexpectedResponse(): ApiError {
  return new ApiError({
    status: null,
    code: "MALFORMED_RESPONSE",
    message: genericMessageFor("MALFORMED_RESPONSE"),
    retryable: false,
  });
}

// Do not pass a password/receipt through a query cache or navigation URL.
// The client-created receipt is persisted before sending the request so
// an ambiguous/lost response can still be tracked without authentication.
async function submitPhotoErasure(token: string, password: string, receipt: string): Promise<ErasureStatus> {
  const result = await request<{ status?: unknown; receipt?: unknown }>("/me/erasure", {
    method: "POST",
    redirect: "error",
    body: { password, receipt },
    headers: { "Cache-Control": "no-store", Authorization: `Bearer ${token}` },
  });
  if (result?.status !== "pending" || result.receipt !== receipt) throw unexpectedResponse();
  return "pending";
}

// Pin the exact original access credential for capability, identity and
// submission. Unlike normal requests, no automatic refresh/replay: a
// sign-out/account switch must never redirect an irreversible request to
// whichever account subsequently signs in.
export async function captureErasureSession() {
  const token = await tokenStorage.getAccessToken();
  if (!token) throw unexpectedResponse();
  const headers = { Authorization: `Bearer ${token}`, "Cache-Control": "no-store" };
  return {
    currentAccount: () => request<MeResponse>("/me", { headers, redirect: "error" }),
    getConsent: () => request<ConsentStatus>("/consent", { headers, redirect: "error" }),
    submit: (password: string, receipt: string) => submitPhotoErasure(token, password, receipt),
  };
}

export async function lookupPhotoErasure(receipt: string): Promise<ErasureStatus | "unconfirmed"> {
  try {
    const result = await request<{ status?: unknown }>("/me/erasure", {
      redirect: "error",
      headers: { "X-Niziri-Erasure-Receipt": receipt, "Cache-Control": "no-store" },
    });
    if (result?.status !== "pending" && result?.status !== "complete") throw unexpectedResponse();
    return result.status;
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return "unconfirmed";
    throw err;
  }
}
