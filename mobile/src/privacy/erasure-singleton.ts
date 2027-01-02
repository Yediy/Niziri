import { captureErasureSession, lookupPhotoErasure } from "@/api/erasure-api";
import { createExpoSecureStoreAdapter } from "@/auth/secure-store-adapter";
import { API_BASE_URL } from "@/constants/config";
import { createErasureFlow } from "./erasure-flow";
import { createErasureReceiptStorage, generateErasureReceipt } from "./erasure-receipt";

export const erasureReceiptStorage = createErasureReceiptStorage(
  createExpoSecureStoreAdapter(true), API_BASE_URL,
);
export const erasureFlow = createErasureFlow({
  storage: erasureReceiptStorage,
  randomReceipt: generateErasureReceipt,
  capture: captureErasureSession,
  lookup: lookupPhotoErasure,
});
