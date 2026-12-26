import test from "node:test";
import assert from "node:assert/strict";

import { rotateProxyKey, scanModels } from "../../src/roxyllm/opencode/plugin/proxy.js";

const KEY = "sentinel-proxy-key";
const BASE_URL = "http://proxy.example/v1";

test("scanModels sends the current key and redacts model fields", async () => {
  let request;
  const models = await scanModels(BASE_URL, KEY, async (url, options) => {
    request = { url, options };
    return {
      ok: true,
      json: async () => ({
        data: [{ id: `model-${KEY}`, name: `Model ${KEY}` }],
      }),
    };
  });

  assert.equal(request.url, `${BASE_URL}/models`);
  assert.equal(request.options.headers.Authorization, `Bearer ${KEY}`);
  assert.deepEqual(models, [{ id: "model-[redacted]", name: "Model [redacted]" }]);
});

test("scanModels does not expose a failing response body", async () => {
  const error = await assert.rejects(
    scanModels(BASE_URL, KEY, async () => ({
      ok: false,
      json: async () => ({ error: KEY }),
    })),
    (caught) => {
      assert.equal(caught.message, "model scan failed");
      assert.equal(caught.message.includes(KEY), false);
      return true;
    },
  );
  assert.equal(error, undefined);
});

test("rotateProxyKey uses POST with the current key", async () => {
  let request;
  const rotated = await rotateProxyKey(BASE_URL, KEY, async (url, options) => {
    request = { url, options };
    return { ok: true, json: async () => ({ api_key: "sentinel-next-key" }) };
  });

  assert.equal(request.url, `${BASE_URL}/apikey/rotate`);
  assert.equal(request.options.method, "POST");
  assert.equal(request.options.headers.Authorization, `Bearer ${KEY}`);
  assert.equal(rotated, "sentinel-next-key");
});

test("rotateProxyKey does not expose a failing response body", async () => {
  await assert.rejects(
    rotateProxyKey(BASE_URL, KEY, async () => ({
      ok: false,
      json: async () => ({ error: KEY }),
    })),
    (caught) => {
      assert.equal(caught.message, "API key rotation failed");
      assert.equal(caught.message.includes(KEY), false);
      return true;
    },
  );
});
