import { ApiError } from "@/api/errors";
import { createInMemorySecureStoreAdapter } from "@/auth/secure-store-adapter";
import { createErasureFlow } from "@/privacy/erasure-flow";
import { createErasureReceiptStorage, toReceipt } from "@/privacy/erasure-receipt";

const receipt = toReceipt(new Uint8Array(32).fill(255));
const validConsent = { consent_type: "facial_analysis", required_policy_version: "2.0", has_valid_consent: false, photo_account_erasure_available: true };
const error = (status: number | null) => new ApiError({ status, code: status === 403 ? "FORBIDDEN" : "NETWORK_ERROR", message: "test", retryable: false });

function fixture() {
  const adapter = createInMemorySecureStoreAdapter();
  const storage = createErasureReceiptStorage(adapter, "https://api.test.invalid");
  const currentAccount = jest.fn(async () => ({ user_id: "account-a" }));
  const getConsent = jest.fn(async () => validConsent);
  const submit = jest.fn<Promise<"pending" | "complete">, [string, string]>(async () => {
    expect(await storage.get()).toEqual({ ownerId: "account-a", receipt });
    return "pending";
  });
  const lookup = jest.fn<Promise<"pending" | "complete" | "unconfirmed">, [string]>(async () => "unconfirmed");
  const randomReceipt = jest.fn(async () => receipt);
  const capture = jest.fn(async () => ({ currentAccount, getConsent, submit }));
  const create = () => createErasureFlow({ storage, randomReceipt, capture, lookup });
  return { adapter, storage, currentAccount, getConsent, submit, lookup, randomReceipt, create, flow: create() };
}

it("encodes all 32 random bytes as an unpadded 43-character base64url receipt", () => {
  expect(receipt).toBe("_".repeat(42) + "8");
  expect(toReceipt(new Uint8Array(32))).toBe("A".repeat(43));
  expect(() => toReceipt(new Uint8Array(16))).toThrow();
});

it("fails closed without an explicit live server capability, even when the consent version is 2.0", async () => {
  const f = fixture();
  f.getConsent.mockResolvedValue({ ...validConsent, photo_account_erasure_available: false });
  expect(await f.flow.request("password", () => true)).toBe("unsupported");
  expect(f.submit).not.toHaveBeenCalled();
  expect(await f.storage.get()).toBeNull();
});

it("securely saves the receipt before submitting and can find it after a new app instance", async () => {
  const f = fixture();
  expect(await f.flow.request("password", () => true)).toBe("pending");
  expect(f.submit).toHaveBeenCalledWith("password", receipt);
  f.lookup.mockResolvedValue("complete");
  expect(await f.create().checkSavedStatus()).toBe("complete");
  expect(f.lookup).toHaveBeenCalledWith(receipt);
});

it("cleans up the local receipt on definitive wrong password without reporting accepted", async () => {
  const f = fixture();
  f.submit.mockRejectedValue(error(403));
  expect(await f.flow.request("wrong", () => true)).toBe("wrong-password");
  expect(await f.storage.get()).toBeNull();
});

it("recovers an accepted lost-response request via receipt without retrying POST", async () => {
  const f = fixture();
  f.submit.mockRejectedValue(error(null));
  f.lookup.mockResolvedValue("pending");
  expect(await f.flow.request("password", () => true)).toBe("pending");
  expect(f.submit).toHaveBeenCalledTimes(1);
});

it("retains ambiguous requests after timeout, reuses the same receipt for a later confirmed retry", async () => {
  const f = fixture();
  f.submit.mockRejectedValueOnce(error(null));
  expect(await f.flow.request("password", () => true)).toBe("unconfirmed");
  expect(await f.storage.get()).toEqual({ ownerId: "account-a", receipt });
  expect(await f.create().request("password", () => true)).toBe("pending");
  expect(f.randomReceipt).toHaveBeenCalledTimes(1);
  expect(f.submit).toHaveBeenCalledTimes(2);
  expect(f.submit).toHaveBeenLastCalledWith("password", receipt);
});

it("does not use an unresolved receipt for another account or changed API origin", async () => {
  const f = fixture();
  await f.storage.set({ ownerId: "account-a", receipt });
  f.currentAccount.mockResolvedValue({ user_id: "account-b" });
  expect(await f.flow.request("password", () => true)).toBe("other-account");
  expect(f.submit).not.toHaveBeenCalled();
  expect(f.lookup).not.toHaveBeenCalled();
  const otherOrigin = createErasureReceiptStorage(f.adapter, "https://different.test.invalid");
  await expect(otherOrigin.get()).rejects.toThrow();
});

it("never requests erasure if the secure store cannot persist a receipt", async () => {
  const f = fixture();
  jest.spyOn(f.storage, "set").mockRejectedValue(new Error("storage failure"));
  expect(await f.flow.request("password", () => true)).toBe("storage-error");
  expect(f.submit).not.toHaveBeenCalled();
});

it("does not submit if the session changed while saving the receipt", async () => {
  const f = fixture();
  let current = true;
  const originalSet = f.storage.set;
  jest.spyOn(f.storage, "set").mockImplementation(async (saved) => {
    await originalSet(saved);
    current = false;
  });
  expect(await f.flow.request("password", () => current)).toBe("unconfirmed");
  expect(f.submit).not.toHaveBeenCalled();
  expect(await f.storage.get()).toBeNull();
});
