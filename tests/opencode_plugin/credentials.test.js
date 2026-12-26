import test from "node:test";
import assert from "node:assert/strict";

import {
  activeCredential,
  connectKey,
  settingsFromCredential,
} from "../../src/roxyllm/opencode/plugin/credentials.js";

function credentialContext() {
  const connections = [];
  let activeID;
  let connectInput;
  const ctx = {
    integration: {
      get: async () => ({ data: { connections } }),
      connect: {
        key: async (input) => {
          connectInput = input;
          connections.push({
            id: "credential-1",
            type: "credential",
            method: "key",
          });
        },
      },
      connection: {
        active: async () => connections.find((connection) => connection.id === activeID),
        resolve: async () => ({
          type: "key",
          key: connectInput?.key,
          metadata: connectInput?.answer,
        }),
      },
    },
    credential: {
      activate: async ({ credentialID }) => {
        activeID = credentialID;
      },
    },
  };
  return { ctx, connections, getConnectInput: () => connectInput };
}

test("connectKey keeps the secret only in the native key argument", async () => {
  const { ctx, getConnectInput } = credentialContext();

  await connectKey(ctx, {
    baseURL: "https://proxy.example/v1",
    apiKey: "sentinel-old-key",
    interval: 0,
  });

  const input = getConnectInput();
  assert.equal(input.key, "sentinel-old-key");
  assert.deepEqual(input.answer, {
    baseURL: "https://proxy.example/v1",
    rotationIntervalMinutes: 0,
  });
  assert.equal(JSON.stringify(input.answer).includes("sentinel-old-key"), false);
});

test("activeCredential resolves only the active native credential", async () => {
  const { ctx } = credentialContext();
  const connection = { id: "credential-1", type: "credential", method: "key" };
  ctx.integration.connection.active = async () => connection;
  ctx.integration.connection.resolve = async () => ({ type: "key", key: "secret" });

  const result = await activeCredential(ctx);

  assert.equal(result.connection, connection);
  assert.equal(result.credential.key, "secret");
});

test("settingsFromCredential ignores credential values", () => {
  const settings = settingsFromCredential(
    {
      key: "sentinel-secret",
      metadata: { baseURL: "http://127.0.0.1:8000", rotationIntervalMinutes: 15 },
    },
    {},
  );

  assert.deepEqual(settings, {
    baseURL: "http://127.0.0.1:8000/v1",
    rotationIntervalMinutes: 15,
  });
  assert.equal(JSON.stringify(settings).includes("sentinel-secret"), false);
});

test("stored rotation interval overrides initial credential metadata", () => {
  const settings = settingsFromCredential(
    {
      key: "sentinel-secret",
      metadata: { baseURL: "https://proxy.example/v1", rotationIntervalMinutes: 15 },
    },
    { rotationIntervalMinutes: 30 },
  );

  assert.deepEqual(settings, {
    baseURL: "https://proxy.example/v1",
    rotationIntervalMinutes: 30,
  });
});
