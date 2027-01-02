import { getRandomBytesAsync } from "expo-crypto";
import type { SecureStoreAdapter } from "@/auth/secure-store-adapter";

// Stable storage label, not the randomly generated receipt credential.
const ERASURE_RECEIPT_STORAGE_LABEL = "privacy.erasure_receipt_v1";
const chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
const receiptPattern = /^[A-Za-z0-9_-]{43}$/;

export function toReceipt(bytes: Uint8Array): string {
  if (bytes.length !== 32) throw new Error("Receipt requires 32 random bytes");
  let encoded = "";
  let value = 0;
  let bits = 0;
  for (const byte of bytes) {
    value = (value << 8) | byte;
    bits += 8;
    while (bits >= 6) {
      bits -= 6;
      encoded += chars[(value >>> bits) & 63];
    }
  }
  if (bits) encoded += chars[(value << (6 - bits)) & 63];
  return encoded;
}

export async function generateErasureReceipt(): Promise<string> {
  return toReceipt(await getRandomBytesAsync(32));
}

export type SavedReceipt = Readonly<{ ownerId: string; receipt: string }>;

export function createErasureReceiptStorage(adapter: SecureStoreAdapter, origin: string) {
  let queue: Promise<unknown> = Promise.resolve();
  function serialize<T>(operation: () => Promise<T>): Promise<T> {
    const next = queue.then(operation, operation);
    queue = next.catch(() => undefined);
    return next;
  }
  return {
    get(): Promise<SavedReceipt | null> {
      return serialize(async () => {
      const raw = await adapter.getItem(ERASURE_RECEIPT_STORAGE_LABEL);
      if (raw === null) return null;
      const parsed = JSON.parse(raw);
      if (parsed?.origin !== origin || typeof parsed.ownerId !== "string" ||
          !parsed.ownerId || typeof parsed.receipt !== "string" || !receiptPattern.test(parsed.receipt)) {
        // Fail closed, including when an app update switches backends.
        // Never send the old credential to a different API origin.
        throw new Error("Stored deletion tracking unavailable for this service");
      }
      return { ownerId: parsed.ownerId, receipt: parsed.receipt };
      });
    },
    set(value: SavedReceipt): Promise<void> {
      return serialize(async () => {
        if (!value.ownerId || !receiptPattern.test(value.receipt)) {
          throw new Error("Invalid deletion tracking record");
        }
        await adapter.setItem(ERASURE_RECEIPT_STORAGE_LABEL, JSON.stringify({ origin, ...value }));
      });
    },
    clear(): Promise<void> {
      return serialize(() => adapter.deleteItem(ERASURE_RECEIPT_STORAGE_LABEL));
    },
  };
}
export type ErasureReceiptStorage = ReturnType<typeof createErasureReceiptStorage>;
