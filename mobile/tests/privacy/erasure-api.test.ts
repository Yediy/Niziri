import { request } from "@/api/client";
import { captureErasureSession, lookupPhotoErasure } from "@/api/erasure-api";
import { ApiError } from "@/api/errors";
import { tokenStorage } from "@/auth/auth-client-singleton";

jest.mock("@/api/client", () => ({ request: jest.fn() }));
jest.mock("@/auth/auth-client-singleton", () => ({ tokenStorage: { getAccessToken: jest.fn() } }));

const req = jest.mocked(request);
const credentials = jest.mocked(tokenStorage.getAccessToken);
const receipt = "A".repeat(43);

beforeEach(() => {
  req.mockReset();
  credentials.mockReset();
});

it("pins the same access token to account check, consent, and destructive request without refresh", async () => {
  credentials.mockResolvedValue("original-account-token");
  const session = await captureErasureSession();
  credentials.mockResolvedValue("another-account-token");
  req.mockResolvedValueOnce({ user_id: "original" });
  await session.currentAccount();
  req.mockResolvedValueOnce({ required_policy_version: "2.0", photo_account_erasure_available: true });
  await session.getConsent();
  req.mockResolvedValueOnce({ status: "pending", receipt });
  expect(await session.submit("password", receipt)).toBe("pending");
  expect(credentials).toHaveBeenCalledTimes(1);
  expect(req).toHaveBeenNthCalledWith(1, "/me", { headers: { Authorization: "Bearer original-account-token", "Cache-Control": "no-store" }, redirect: "error" });
  expect(req).toHaveBeenNthCalledWith(2, "/consent", { headers: { Authorization: "Bearer original-account-token", "Cache-Control": "no-store" }, redirect: "error" });
  expect(req).toHaveBeenNthCalledWith(3, "/me/erasure", {
    method: "POST", body: { password: "password", receipt }, redirect: "error",
    headers: { Authorization: "Bearer original-account-token", "Cache-Control": "no-store" },
  });
});

it("rejects a success response that has the wrong receipt", async () => {
  credentials.mockResolvedValue("token");
  const session = await captureErasureSession();
  req.mockResolvedValue({ status: "pending", receipt: "wrong" });
  await expect(session.submit("password", receipt)).rejects.toThrow(/unexpected response/i);
});

it("checks status via header only, without credentials or redirected URLs", async () => {
  req.mockResolvedValue({ status: "complete" });
  expect(await lookupPhotoErasure(receipt)).toBe("complete");
  expect(req).toHaveBeenCalledWith("/me/erasure", {
    redirect: "error", headers: { "X-Niziri-Erasure-Receipt": receipt, "Cache-Control": "no-store" },
  });
  expect(credentials).not.toHaveBeenCalled();
});

it("404 is unconfirmed, never complete or cancelled", async () => {
  req.mockRejectedValue(new ApiError({ status: 404, code: "NOT_FOUND", message: "not found", retryable: false }));
  expect(await lookupPhotoErasure(receipt)).toBe("unconfirmed");
});
