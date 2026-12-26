import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const source = await readFile(
  new URL("../../src/roxyllm/opencode/plugin/rpc.js", import.meta.url),
  "utf8",
);

test("typed RPC contract has no API-key input or output field", () => {
  assert.equal(source.includes("apiKey"), false);
  assert.equal(source.includes("credential"), false);
});

test("typed RPC contract exposes only sanitized plugin operations", () => {
  for (const method of ["ping", "status", "scan", "setRotation", "rotate"]) {
    assert.match(source, new RegExp(`\\b${method}:`));
  }
  assert.equal(source.includes("configure:"), false);
});
