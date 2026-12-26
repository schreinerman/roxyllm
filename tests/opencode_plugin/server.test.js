import test from "node:test";
import assert from "node:assert/strict";

import { setup } from "../../src/roxyllm/opencode/plugin/server.js";
import { connectKey } from "../../src/roxyllm/opencode/plugin/credentials.js";

const OLD_KEY = "sentinel-old-key";
const NEW_KEY = "sentinel-new-key";
const BASE_URL = "http://proxy.example/v1";

function providerDomain() {
  const transforms = [];
  const providers = new Map();

  async function replay() {
    providers.clear();
    for (const callback of [...transforms]) {
      let active = true;
      const editor = {
        add(input) {
          if (!active) throw new Error("provider editor used outside its transform");
          providers.set(input.info.id, input);
        },
      };
      await callback(editor);
      active = false;
    }
  }

  return {
    providers,
    async transform(callback) {
      transforms.push(callback);
      await replay();
      return {
        async dispose() {
          const index = transforms.indexOf(callback);
          if (index >= 0) transforms.splice(index, 1);
          await replay();
        },
      };
    },
    async reload() {
      await replay();
    },
  };
}

function context() {
  const connections = [];
  const credentials = new Map();
  const storage = new Map();
  const provider = providerDomain();
  const rpc = {};
  let activeID;
  let nextID = 1;

  const ctx = {
    integration: {
      get: async () => ({ data: { connections } }),
      connect: {
        key: async (input) => {
          const id = `credential-${nextID++}`;
          connections.push({ id, type: "credential", method: "key" });
          credentials.set(id, { key: input.key, metadata: input.answer });
          activeID = id;
        },
      },
      connection: {
        active: async () => connections.find((connection) => connection.id === activeID),
        resolve: async (connection) => {
          const credential = credentials.get(connection.id);
          return credential
            ? { type: "key", key: credential.key, metadata: credential.metadata }
            : undefined;
        },
      },
      transform: async (callback) => {
        await callback({ method: { update() {} } });
        return { async dispose() {} };
      },
      reload: async () => {},
    },
    credential: {
      activate: async ({ credentialID }) => {
        activeID = credentialID;
      },
    },
    provider,
    storage: {
      get: async (key) => storage.get(key),
      set: async (key, value) => storage.set(key, value),
    },
    rpc: {
      register: async (_definition, handlers) => {
        Object.assign(rpc, handlers);
        return { async dispose() {} };
      },
    },
    event: {
      subscribe: ({ signal }) => (async function* () {
        await new Promise((resolve) => {
          if (signal.aborted) resolve();
          else signal.addEventListener("abort", resolve, { once: true });
        });
      })(),
    },
  };

  return { ctx, provider, rpc, storage, connections, credentials };
}

function installFetch(t, requests) {
  const original = globalThis.fetch;
  let currentKey = OLD_KEY;
  globalThis.fetch = async (url, options) => {
    const authorization = options.headers.Authorization;
    requests.push({ url, method: options.method, authorization });
    if (url.endsWith("/models")) {
      if (authorization !== `Bearer ${currentKey}`) return { ok: false };
      return {
        ok: true,
        json: async () => ({
          data: [
            { id: "model-a", name: "Model A" },
            { id: "model-b", name: "Model B" },
          ],
        }),
      };
    }
    if (url.endsWith("/apikey/rotate")) {
      if (authorization !== `Bearer ${currentKey}` || options.method !== "POST") {
        return { ok: false };
      }
      currentKey = NEW_KEY;
      return { ok: true, json: async () => ({ api_key: NEW_KEY }) };
    }
    return { ok: false };
  };
  t.after(() => {
    globalThis.fetch = original;
  });
}

async function harness(t) {
  const requests = [];
  installFetch(t, requests);
  const state = context();
  const cleanup = await setup(state.ctx);
  t.after(async () => {
    if (cleanup) await cleanup();
  });
  return { ...state, requests };
}

test("provider transforms remain valid when a scan publishes models", async (t) => {
  const state = await harness(t);
  await connectKey(state.ctx, { baseURL: BASE_URL, apiKey: OLD_KEY, interval: 0 });

  const status = await state.rpc.scan({});

  assert.equal(status.ok, true);
  assert.equal(status.connected, true);
  assert.deepEqual(status.models, ["model-a", "model-b"]);
  assert.equal(state.provider.providers.get("roxyllm").models.length, 2);
  assert.equal(JSON.stringify(status).includes(OLD_KEY), false);
});

test("rotation uses the current key and stores only non-secret settings", async (t) => {
  const state = await harness(t);
  await connectKey(state.ctx, { baseURL: BASE_URL, apiKey: OLD_KEY, interval: 0 });
  await state.rpc.setRotation({ intervalMinutes: 15 });

  const status = await state.rpc.rotate({});

  assert.equal(status.ok, true);
  assert.equal(status.rotationEnabled, true);
  assert.equal(status.rotationIntervalMinutes, 15);
  assert.equal(status.connected, true);
  assert.equal(state.requests[0].authorization, `Bearer ${OLD_KEY}`);
  assert.equal(state.requests.at(-1).authorization, `Bearer ${NEW_KEY}`);
  assert.equal(JSON.stringify(status).includes(OLD_KEY), false);
  assert.equal(JSON.stringify(status).includes(NEW_KEY), false);
  assert.equal(JSON.stringify([...state.storage.values()]).includes(OLD_KEY), false);
  assert.equal(JSON.stringify([...state.storage.values()]).includes(NEW_KEY), false);
});
