import { test } from "node:test";
import assert from "node:assert/strict";
import { paymentProofPath } from "../lib/payment-proof.ts";

test("proof images are always loaded through the authorized request ID route", () => {
  const id = "00000000-0000-4000-a000-000000000001";
  assert.equal(paymentProofPath(id), `/api/v1/coins/screenshots/${id}`);
  for (const invalid of ["", "https://example.test/image", "../other", id + "?url=external"]) {
    assert.equal(paymentProofPath(invalid), undefined);
  }
});
