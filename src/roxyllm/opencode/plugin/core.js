export const DEFAULT_BASE_URL = "http://127.0.0.1:8000/v1";
export const MAX_ROTATION_INTERVAL_MINUTES = 35791;

export function normalizeBaseURL(value) {
  if (typeof value !== "string" || value.trim() === "") {
    throw new Error("proxy URL is required");
  }
  let parsed;
  try {
    parsed = new URL(value.trim());
  } catch {
    throw new Error("proxy URL must be a valid http(s) URL");
  }
  if (
    !["http:", "https:"].includes(parsed.protocol) ||
    !parsed.host ||
    parsed.username !== "" ||
    parsed.password !== "" ||
    parsed.search !== "" ||
    parsed.hash !== ""
  ) {
    throw new Error("proxy URL must be an http(s) URL without credentials, query, or fragment");
  }
  let path = parsed.pathname.replace(/\/+$/, "");
  if (!path.endsWith("/v1")) path += "/v1";
  return `${parsed.origin}${path || "/v1"}`;
}

export function normalizeInterval(value) {
  if (value === undefined || value === null || value === "") return 0;
  const interval = typeof value === "string" && value.trim() !== "" ? Number(value) : value;
  if (
    typeof interval !== "number" ||
    !Number.isInteger(interval) ||
    interval < 0 ||
    interval > MAX_ROTATION_INTERVAL_MINUTES
  ) {
    throw new Error(
      `rotation interval must be an integer from 0 to ${MAX_ROTATION_INTERVAL_MINUTES} minutes`,
    );
  }
  return interval;
}

export function redactSecrets(value, secrets) {
  let result = String(value);
  for (const secret of secrets) {
    if (typeof secret === "string" && secret.length > 0) {
      result = result.split(secret).join("[redacted]");
    }
  }
  return result;
}

export function modelFromResponse(document, ...secrets) {
  if (!document || typeof document !== "object" || !Array.isArray(document.data)) {
    throw new Error("model scan returned an invalid response");
  }
  const models = [];
  for (const item of document.data) {
    if (!item || typeof item !== "object" || typeof item.id !== "string" || item.id === "") {
      continue;
    }
    const id = redactSecrets(item.id, secrets);
    const name = redactSecrets(typeof item.name === "string" && item.name ? item.name : item.id, secrets);
    if (id !== "") models.push({ id, name });
  }
  return models;
}

export function settingsFromMetadata(metadata, fallback = {}) {
  const baseURL = typeof metadata?.baseURL === "string"
    ? metadata.baseURL
    : fallback.baseURL;
  const interval = metadata?.rotationIntervalMinutes ?? fallback.rotationIntervalMinutes;
  return {
    baseURL: baseURL ? normalizeBaseURL(baseURL) : null,
    rotationIntervalMinutes: normalizeInterval(interval),
  };
}
