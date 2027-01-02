import { submitAnalysis } from "@/api/analysis-api";
import { authorizedRequest } from "@/auth/auth-client-singleton";

jest.mock("@/constants/config", () => ({ PHOTO_ANALYSIS_ENABLED: false }));
jest.mock("@/auth/auth-client-singleton", () => ({ authorizedRequest: jest.fn() }));

test("an account-only beta never sends a face-photo upload to the API", async () => {
  await expect(submitAnalysis({ image_base64: "test-fixture", request_id: "test-id" }))
    .rejects.toThrow("not available in this beta");
  expect(authorizedRequest).not.toHaveBeenCalled();
});
