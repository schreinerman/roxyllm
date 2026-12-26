import { Model, Provider } from "@opencode/plugin";

import {
  DEFAULT_BASE_URL,
  MAX_ROTATION_INTERVAL_MINUTES,
  normalizeInterval,
} from "./core.js";
import {
  INTEGRATION_ID,
  activeCredential,
  connectKey,
  settingsFromCredential,
} from "./credentials.js";
import { rotateProxyKey, scanModels } from "./proxy.js";
import { RoxyLLM } from "./rpc.js";

const PROVIDER_ID = "roxyllm";
const STORAGE_KEY = "roxyllm.rotation";
const PROVIDER_PACKAGE = "@opencode/ai/providers/openai-compatible";

export async function setup(ctx) {
  let closed = false;
  let timer;
  let timerKey;
  let operationQueue = Promise.resolve();
  let state = {
    connection: undefined,
    credential: undefined,
    settings: { baseURL: DEFAULT_BASE_URL, rotationIntervalMinutes: 0 },
    models: [],
    connected: false,
    error: undefined,
  };

  function enqueue(operation) {
    const result = operationQueue.then(operation, operation);
    operationQueue = result.catch(() => {});
    return result;
  }

  function clearTimer() {
    if (timer) clearTimeout(timer);
    timer = undefined;
    timerKey = undefined;
  }

  function publicStatus(overrides = {}) {
    const configured = Boolean(
      state.credential?.type === "key" && state.settings.baseURL,
    );
    const status = {
      ok: overrides.ok ?? !state.error,
      configured,
      baseURL: state.settings.baseURL ?? DEFAULT_BASE_URL,
      rotationEnabled: state.settings.rotationIntervalMinutes > 0,
      rotationIntervalMinutes: state.settings.rotationIntervalMinutes,
      connected: state.connected,
      models: state.models.map((model) => model.id),
    };
    const error = overrides.error ?? state.error;
    if (error) status.error = error;
    return status;
  }

  async function loadSettings(connection, credential) {
    let stored;
    try {
      stored = await ctx.storage.get(STORAGE_KEY);
    } catch {
      stored = undefined;
    }
    const fallback = {};
    if (
      stored &&
      stored.connectionID === connection?.id &&
      typeof stored.rotationIntervalMinutes === "number"
    ) {
      try {
        fallback.rotationIntervalMinutes = normalizeInterval(
          stored.rotationIntervalMinutes,
        );
      } catch {
        // Invalid stored settings are ignored; credential metadata remains the
        // safe fallback and never contains a key.
      }
    }
    const settings = settingsFromCredential(credential, fallback);
    if (!settings.baseURL && !credential) settings.baseURL = DEFAULT_BASE_URL;
    return settings;
  }

  function addProvider(editor) {
    try {
      const models = state.models.map((model) => ({
        ...Model.Info.default(PROVIDER_ID, model.id),
        name: model.name,
      }));
      editor.add({
        info: {
          ...Provider.Info.empty(PROVIDER_ID),
          integrationID: INTEGRATION_ID,
          name: "RoxyLLM",
          package: PROVIDER_PACKAGE,
          settings: {
            baseURL: state.settings.baseURL ?? DEFAULT_BASE_URL,
            apiKey: false,
          },
        },
        models,
        sourceConnection: state.connection,
      });
    } catch {
      state.error = "provider update failed";
    }
  }

  async function publish() {
    if (closed) return;
    try {
      await ctx.provider.reload();
    } catch {
      state.error = "provider update failed";
    }
  }

  function syncTimer() {
    const key = [
      state.connection?.id ?? "none",
      state.settings.baseURL ?? "",
      state.settings.rotationIntervalMinutes,
    ].join(":");
    if (timerKey === key) return;
    clearTimer();
    timerKey = key;
    if (
      closed ||
      !state.connection ||
      !state.settings.baseURL ||
      state.settings.rotationIntervalMinutes <= 0
    ) {
      return;
    }
    timer = setTimeout(() => {
      timer = undefined;
      timerKey = undefined;
      enqueue(() => rotateNow()).catch(() => {});
    }, state.settings.rotationIntervalMinutes * 60_000);
    timer.unref?.();
  }

  async function refreshNow({ scan = true } = {}) {
    if (closed) return publicStatus();
    let current;
    let settings;
    try {
      current = await activeCredential(ctx);
      settings = await loadSettings(current.connection, current.credential);
    } catch {
      state = { ...state, connected: false, error: "credential status unavailable" };
      await publish();
      return publicStatus({ ok: false });
    }
    const sameConnection = state.connection?.id === current.connection?.id;
    if (
      current.credential?.type !== "key" ||
      !settings.baseURL
    ) {
      state = {
        connection: current.connection,
        credential: current.credential,
        settings,
        models: [],
        connected: false,
        error: current.credential ? "RoxyLLM proxy URL is missing" : undefined,
      };
      await publish();
      syncTimer();
      return publicStatus();
    }
    if (!scan) {
      state = {
        connection: current.connection,
        credential: current.credential,
        settings,
        models: sameConnection ? state.models : [],
        connected: sameConnection ? state.connected : false,
        error: sameConnection ? state.error : undefined,
      };
      await publish();
      syncTimer();
      return publicStatus();
    }
    let models;
    try {
      models = await scanModels(settings.baseURL, current.credential.key);
    } catch {
      state = {
        connection: current.connection,
        credential: current.credential,
        settings,
        models: [],
        connected: false,
        error: "model scan failed",
      };
      await publish();
      syncTimer();
      return publicStatus({ ok: false });
    }
    state = {
      connection: current.connection,
      credential: current.credential,
      settings,
      models,
      connected: true,
      error: undefined,
    };
    await publish();
    syncTimer();
    return publicStatus();
  }

  async function rotateNow() {
    if (closed) return publicStatus();
    let current;
    let settings;
    try {
      current = await activeCredential(ctx);
      settings = await loadSettings(current.connection, current.credential);
    } catch {
      state = { ...state, connected: false, error: "credential status unavailable" };
      return publicStatus({ ok: false });
    }
    if (current.credential?.type !== "key" || !settings.baseURL) {
      state = { ...state, connected: false, error: "RoxyLLM is not configured" };
      return publicStatus({ ok: false });
    }
    const interval = settings.rotationIntervalMinutes;
    try {
      // The old key is used only inside this request. The new key is passed
      // directly to OpenCode's native credential flow and is never returned.
      const newKey = await rotateProxyKey(settings.baseURL, current.credential.key);
      await connectKey(ctx, {
        baseURL: settings.baseURL,
        apiKey: newKey,
        interval,
      });
      await ctx.integration.reload();
      const activated = await activeCredential(ctx);
      if (!activated.connection) throw new Error("credential activation failed");
      await ctx.storage.set(STORAGE_KEY, {
        connectionID: activated.connection.id,
        rotationIntervalMinutes: interval,
      });
      return await refreshNow({ scan: true });
    } catch {
      state = {
        ...state,
        models: [],
        connected: false,
        error: "API key rotation failed",
      };
      await publish();
      syncTimer();
      return publicStatus({ ok: false });
    }
  }

  const integrationRegistration = await ctx.integration.transform((editor) => {
    editor.method.update({
      integrationID: INTEGRATION_ID,
      method: {
        type: "key",
        label: "RoxyLLM",
        form: [
          {
            key: "baseURL",
            type: "string",
            title: "RoxyLLM proxy URL",
            description: "HTTP(S) proxy base URL; /v1 is added automatically",
            required: true,
            default: DEFAULT_BASE_URL,
          },
          {
            key: "rotationIntervalMinutes",
            type: "integer",
            title: "API-key rotation interval in minutes",
            description: "0 disables rotation; a positive value enables it",
            required: true,
            minimum: 0,
            maximum: MAX_ROTATION_INTERVAL_MINUTES,
            default: 0,
          },
        ],
      },
    });
  });

  const providerRegistration = await ctx.provider.transform((editor) => {
    addProvider(editor);
  });

  const rpcRegistration = await ctx.rpc.register(RoxyLLM, {
    ping: async () => ({ ok: true }),
    status: async () => enqueue(() => refreshNow({ scan: false })),
    scan: async () => enqueue(() => refreshNow({ scan: true })),
    setRotation: async (input) => {
      let interval;
      try {
        interval = normalizeInterval(input.intervalMinutes);
      } catch {
        return publicStatus({ ok: false, error: "invalid rotation interval" });
      }
      return enqueue(async () => {
        const current = await activeCredential(ctx);
        if (!current.connection || current.credential?.type !== "key") {
          return publicStatus({ ok: false, error: "RoxyLLM is not configured" });
        }
        await ctx.storage.set(STORAGE_KEY, {
          connectionID: current.connection.id,
          rotationIntervalMinutes: interval,
        });
        const settings = await loadSettings(current.connection, current.credential);
        state = {
          connection: current.connection,
          credential: current.credential,
          settings,
          models: state.models,
          connected: state.connected,
          error: undefined,
        };
        await publish();
        syncTimer();
        return publicStatus();
      });
    },
    rotate: async () => enqueue(() => rotateNow()),
  });

  await refreshNow({ scan: true });

  const eventController = new AbortController();
  const eventTask = (async () => {
    const events = ctx.event.subscribe({
      types: ["credential.switched", "credential.updated", "integration.updated"],
      signal: eventController.signal,
    });
    for await (const event of events) {
      if (
        (event.type === "credential.switched" || event.type === "credential.updated") &&
        event.data.integrationID !== INTEGRATION_ID
      ) {
        continue;
      }
      await enqueue(() => refreshNow({ scan: true }));
    }
  })().catch(() => {});

  return async () => {
    closed = true;
    clearTimer();
    eventController.abort();
    await eventTask;
    await Promise.all(
      [rpcRegistration, integrationRegistration, providerRegistration].map((registration) =>
        registration.dispose(),
      ),
    );
  };
}
