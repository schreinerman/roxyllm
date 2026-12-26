import test from "node:test";
import assert from "node:assert/strict";

import tui from "../../src/roxyllm/opencode/plugin/tui.js";

const OLD_KEY = "sentinel-tui-old-key";
const NEW_KEY = "sentinel-tui-new-key";

function context(status) {
  const toasts = [];
  const commands = new Map();
  const calls = [];
  const rpc = {
    status: async () => status,
    scan: async () => status,
    rotate: async () => status,
    setRotation: async (input) => {
      calls.push(input);
      return status;
    },
  };
  const ctx = {
    client: { rpc: () => rpc },
    ui: {
      toast: { show: (toast) => toasts.push(toast) },
      dialog: { prompt: async () => undefined },
    },
    keymap: {
      layer: (factory) => {
        for (const command of factory().commands) commands.set(command.id, command);
      },
      dispatch: async () => {},
    },
  };
  tui.setup(ctx);
  return { toasts, commands, calls };
}

test("TUI status never renders key material from an RPC error", async () => {
  const state = context({
    ok: false,
    configured: true,
    baseURL: "http://proxy.example/v1",
    rotationEnabled: false,
    rotationIntervalMinutes: 0,
    connected: false,
    models: [],
    error: `failed ${OLD_KEY} and ${NEW_KEY}`,
  });

  await state.commands.get("roxyllm.status").run();

  assert.equal(state.toasts.length, 1);
  assert.equal(state.toasts[0].message.includes(OLD_KEY), false);
  assert.equal(state.toasts[0].message.includes(NEW_KEY), false);
});

test("TUI rotation command accepts a positive interval", async () => {
  const state = context({
    ok: true,
    configured: true,
    baseURL: "http://proxy.example/v1",
    rotationEnabled: true,
    rotationIntervalMinutes: 15,
    connected: true,
    models: ["model-a"],
  });

  await state.commands.get("roxyllm.rotation").run("15");

  assert.deepEqual(state.calls, [{ intervalMinutes: 15 }]);
  assert.equal(state.toasts[0].message.includes("rotation every 15 minutes"), true);
});

test("TUI rotation command rejects a negative interval without calling RPC", async () => {
  const state = context({
    ok: true,
    configured: true,
    baseURL: "http://proxy.example/v1",
    rotationEnabled: false,
    rotationIntervalMinutes: 0,
    connected: true,
    models: [],
  });

  await state.commands.get("roxyllm.rotation").run("-1");

  assert.deepEqual(state.calls, []);
  assert.equal(state.toasts[0].message, "Enter a non-negative integer number of minutes");
});
