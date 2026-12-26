import { Plugin } from "@opencode/plugin/tui";

import { RoxyLLM } from "./rpc.js";

function statusMessage(status) {
  const rotation = status.rotationEnabled
    ? `rotation every ${status.rotationIntervalMinutes} minutes`
    : "rotation disabled";
  const message = [
    status.configured ? "configured" : "not configured",
    rotation,
    `${status.models.length} models`,
  ].join("; ");
  return status.ok ? message : `${message}; operation failed`;
}

export default Plugin.define({
  id: "roxyllm",
  setup(ctx) {
    const rpc = ctx.client.rpc(RoxyLLM);

    function show(status) {
      ctx.ui.toast.show({
        title: "RoxyLLM",
        message: statusMessage(status),
        variant: status.ok ? "success" : "error",
      });
    }

    function showError(message) {
      ctx.ui.toast.show({ title: "RoxyLLM", message, variant: "error" });
    }

    ctx.keymap.layer(() => ({
      commands: [
        {
          id: "roxyllm.connect",
          title: "Connect RoxyLLM",
          slash: { name: "roxyllm-connect" },
          run: () => ctx.keymap.dispatch("provider.connect", "roxyllm"),
        },
        {
          id: "roxyllm.status",
          title: "RoxyLLM status",
          slash: { name: "roxyllm-status" },
          run: async () => {
            try {
              show(await rpc.status({}));
            } catch {
              showError("RoxyLLM status unavailable");
            }
          },
        },
        {
          id: "roxyllm.scan",
          title: "Scan RoxyLLM models",
          slash: { name: "roxyllm-scan" },
          run: async () => {
            try {
              show(await rpc.scan({}));
            } catch {
              showError("RoxyLLM model scan failed");
            }
          },
        },
        {
          id: "roxyllm.rotate",
          title: "Rotate RoxyLLM API key",
          slash: { name: "roxyllm-rotate" },
          run: async () => {
            try {
              show(await rpc.rotate({}));
            } catch {
              showError("RoxyLLM API key rotation failed");
            }
          },
        },
        {
          id: "roxyllm.rotation",
          title: "Set RoxyLLM rotation interval",
          slash: { name: "roxyllm-rotation", arguments: true },
          run: async (input) => {
            const value = input ?? (await ctx.ui.dialog.prompt({
              title: "RoxyLLM rotation interval",
              description: "Minutes; 0 disables rotation",
              placeholder: "0",
            }));
            if (value === undefined) return;
            const interval = Number(value);
            if (!Number.isInteger(interval) || interval < 0) {
              showError("Enter a non-negative integer number of minutes");
              return;
            }
            try {
              show(await rpc.setRotation({ intervalMinutes: interval }));
            } catch {
              showError("RoxyLLM rotation setting failed");
            }
          },
        },
      ],
    }));
  },
});
