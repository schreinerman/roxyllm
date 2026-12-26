import test from "node:test";
import assert from "node:assert/strict";

import {
  normalizeBaseURL,
  normalizeInterval,
  modelFromResponse,
  redactSecrets,
  settingsFromMetadata,
} from "../../src/roxyllm/opencode/plugin/core.js";

test("normalizeBaseURL accepts a proxy base and appends /v1", () => {
  assert.equal(normalizeBaseURL("http://127.0.0.1:8000"), "http://127.0.0.1:8000/v1");
  assert.equal(normalizeBaseURL("https://proxy.example/v1/"), "https://proxy.example/v1");
});

test("normalizeBaseURL rejects credentials and query strings", () => {
  assert.throws(() => normalizeBaseURL("https://user:pass@proxy.example"), /proxy URL/);
  assert.throws(() => normalizeBaseURL("https://proxy.example/v1?x=1"), /proxy URL/);
});

test("normalizeInterval is disabled by default and accepts positive values", () => {
  assert.equal(normalizeInterval(undefined), 0);
  assert.equal(normalizeInterval(0), 0);
  assert.equal(normalizeInterval(15), 15);
  assert.throws(() => normalizeInterval(-1), /interval/);
  assert.throws(() => normalizeInterval(1.5), /interval/);
});

test("modelFromResponse maps proxy model data without secret material", () => {
  const models = modelFromResponse(
    { data: [{ id: "model-a", name: "Model A" }, { id: "model-b" }] },
    "secret-key",
  );
  assert.deepEqual(models.map((model) => model.id), ["model-a", "model-b"]);
  assert.equal(models[0].name, "Model A");
  assert.equal(models[1].name, "model-b");
});

test("redactSecrets removes current and rotated key material", () => {
  assert.equal(redactSecrets("key=old-key; next=new-key", ["old-key", "new-key"]), "key=[redacted]; next=[redacted]");
});

test("modelFromResponse redacts key material embedded in model fields", () => {
  const models = modelFromResponse(
    { data: [{ id: "model-old-key", name: "Model old-key" }] },
    "old-key",
  );

  assert.deepEqual(models, [{ id: "model-[redacted]", name: "Model [redacted]" }]);
  assert.equal(JSON.stringify(models).includes("old-key"), false);
});

test("settingsFromMetadata prefers connection metadata and persists only settings", () => {
  const settings = settingsFromMetadata(
    { baseURL: "https://proxy.example", rotationIntervalMinutes: 30, apiKey: "must-not-be-used" },
    { baseURL: "http://127.0.0.1:8000", rotationIntervalMinutes: 0 },
  );

  assert.deepEqual(settings, {
    baseURL: "https://proxy.example/v1",
    rotationIntervalMinutes: 30,
  });
  assert.equal("apiKey" in settings, false);
});
