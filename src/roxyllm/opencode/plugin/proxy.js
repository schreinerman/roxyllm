import { modelFromResponse } from "./core.js";

const TIMEOUT_MS = 15_000;

function requestOptions(key, method = "GET") {
  return {
    method,
    headers: { Authorization: `Bearer ${key}` },
    signal: AbortSignal.timeout(TIMEOUT_MS),
  };
}

async function responseJSON(response, message) {
  try {
    return await response.json();
  } catch {
    throw new Error(message);
  }
}

export async function scanModels(baseURL, key, fetchImpl = globalThis.fetch) {
  let response;
  try {
    response = await fetchImpl(`${baseURL}/models`, requestOptions(key));
  } catch {
    throw new Error("model scan failed");
  }
  if (!response.ok) throw new Error("model scan failed");
  const document = await responseJSON(response, "model scan failed");
  try {
    return modelFromResponse(document, key);
  } catch {
    throw new Error("model scan failed");
  }
}

export async function rotateProxyKey(baseURL, key, fetchImpl = globalThis.fetch) {
  let response;
  try {
    response = await fetchImpl(
      `${baseURL}/apikey/rotate`,
      requestOptions(key, "POST"),
    );
  } catch {
    throw new Error("API key rotation failed");
  }
  if (!response.ok) throw new Error("API key rotation failed");
  const document = await responseJSON(response, "API key rotation failed");
  if (typeof document?.api_key !== "string" || document.api_key === "") {
    throw new Error("API key rotation failed");
  }
  return document.api_key;
}
