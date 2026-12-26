import { settingsFromMetadata } from "./core.js";

export const INTEGRATION_ID = "roxyllm";

export async function activeCredential(ctx) {
  const connection = await ctx.integration.connection.active(INTEGRATION_ID);
  if (!connection || connection.type !== "credential") {
    return { connection, credential: undefined };
  }
  const credential = await ctx.integration.connection.resolve(connection);
  return { connection, credential };
}

export function settingsFromCredential(credential, fallback = {}) {
  const metadata = credential?.metadata ?? {};
  const baseURL = typeof metadata.baseURL === "string" ? metadata.baseURL : fallback.baseURL;
  // Plugin storage is the later, explicit user choice and therefore wins over
  // the initial value copied into credential metadata.
  const interval = fallback.rotationIntervalMinutes ?? metadata.rotationIntervalMinutes;
  return settingsFromMetadata({ baseURL, rotationIntervalMinutes: interval }, {});
}

export async function connectKey(ctx, { baseURL, apiKey, interval }) {
  const before = await ctx.integration.get({ integrationID: INTEGRATION_ID });
  const previousIDs = new Set(
    before.data.connections
      .filter((connection) => connection.type === "credential")
      .map((connection) => connection.id),
  );
  await ctx.integration.connect.key({
    integrationID: INTEGRATION_ID,
    key: apiKey,
    label: "RoxyLLM",
    answer: { baseURL, rotationIntervalMinutes: interval },
  });
  const after = await ctx.integration.get({ integrationID: INTEGRATION_ID });
  const created = after.data.connections.find(
    (connection) =>
      connection.type === "credential" &&
      connection.method === "key" &&
      !previousIDs.has(connection.id),
  );
  if (created) {
    const active = await ctx.integration.connection.active(INTEGRATION_ID);
    if (!active || active.id !== created.id) {
      await ctx.credential.activate({ credentialID: created.id });
    }
  }
  const current = await activeCredential(ctx);
  if (current.credential?.type !== "key" || current.credential.key !== apiKey) {
    throw new Error("credential activation failed");
  }
  return current;
}
