import { Rpc } from "@opencode/plugin/rpc";

const object = { type: "object", additionalProperties: false };
const statusOutput = {
  type: "object",
  properties: {
    ok: { type: "boolean" },
    configured: { type: "boolean" },
    baseURL: { type: "string" },
    rotationEnabled: { type: "boolean" },
    rotationIntervalMinutes: { type: "number" },
    connected: { type: "boolean" },
    models: { type: "array", items: { type: "string" } },
    error: { type: "string" },
  },
  required: [
    "ok",
    "configured",
    "baseURL",
    "rotationEnabled",
    "rotationIntervalMinutes",
    "connected",
    "models",
  ],
  additionalProperties: false,
};
const okOutput = {
  type: "object",
  properties: { ok: { type: "boolean" } },
  required: ["ok"],
  additionalProperties: false,
};

export const RoxyLLM = Rpc.define({
  id: "roxyllm-opencode",
  methods: {
    ping: { input: object, output: okOutput },
    status: { input: object, output: statusOutput },
    scan: { input: object, output: statusOutput },
    setRotation: {
      input: {
        type: "object",
        properties: { intervalMinutes: { type: "number" } },
        required: ["intervalMinutes"],
        additionalProperties: false,
      },
      output: statusOutput,
    },
    rotate: { input: object, output: statusOutput },
  },
  events: {},
});
