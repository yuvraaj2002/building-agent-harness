import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {test} from "vitest";
import vm from "node:vm";
import { stripTypeScriptTypes } from "node:module";

// Compile the real client with mocked platform imports and HTTP responses.
const source = readFileSync(new URL("../src/api/client.ts", import.meta.url), "utf8")
  .replaceAll("import.meta.env", "({})");
const compiled = stripTypeScriptTypes(source, {mode: "transform"})
  .replace(/^import .* from .*;$/gm, "")
  .replaceAll("export ", "");
function client(response) {
  return vm.runInNewContext(`${compiled}; ({ApiError, getSession, postSteer})`, {
    fetch: async () => response, URLSearchParams, isTauri: () => false,
  });
}

for (const [status, detail] of [[404, "Session missing"], [409, {error: "run_in_progress"}],
  [422, [{loc: ["body", "provider"], msg: "Extra inputs are not permitted"}]]]) {
  test(`HTTP ${status} retains status and structured detail`, async () => {
    const api = client(new Response(JSON.stringify({detail}), {status}));
    await assert.rejects(api.getSession("session"), error => {
      assert.ok(error instanceof api.ApiError);
      assert.equal(error.status, status);
      assert.deepEqual(error.detail, detail);
      assert.equal(error.message, typeof detail === "string" ? detail : JSON.stringify(detail));
      return true;
    });
  });
}

test("non-JSON server errors retain HTTP status", async () => {
  const api = client(new Response("Unavailable", {status: 503, statusText: "Service Unavailable"}));
  await assert.rejects(api.getSession("session"), error => error.status === 503 && error.message === "503 Service Unavailable");
});

test("steering conflict keeps its string error return", async () => {
  const api = client(new Response(JSON.stringify({detail: "Already pending"}), {status: 409}));
  assert.equal((await api.postSteer("session", "run", "hello")).error, "Already pending");
});
