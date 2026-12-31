export const API_REQUEST_TIMEOUT_MS = 20_000;
export const API_UPLOAD_TIMEOUT_MS = 120_000;

async function runWithTimeout(operation, timeoutMs) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  try {
    return await operation(controller.signal);
  } catch (error) {
    if (error?.name === "AbortError") {
      const timeoutError = new Error(
        "TerraLedger did not respond in time. Check your connection and try again.",
      );
      timeoutError.code = "REQUEST_TIMEOUT";
      throw timeoutError;
    }
    throw error;
  } finally {
    clearTimeout(timeoutId);
  }
}

export function fetchWithTimeout(url, options = {}, timeoutMs = API_REQUEST_TIMEOUT_MS) {
  return runWithTimeout(
    (signal) => fetch(url, { ...options, signal }),
    timeoutMs,
  );
}

export function fetchJsonWithTimeout(url, options = {}, timeoutMs = API_REQUEST_TIMEOUT_MS) {
  return runWithTimeout(async (signal) => {
    const response = await fetch(url, { ...options, signal });
    const isJson = (response.headers.get("content-type") || "").toLowerCase().includes("application/json");
    let result = {};
    if (isJson) {
      try {
        result = await response.json();
      } catch (error) {
        if (error?.name === "AbortError") throw error;
      }
    }
    return { response, isJson, result };
  }, timeoutMs);
}
