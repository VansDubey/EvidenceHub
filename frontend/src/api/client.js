/** Resolve the API base URL from Vite's environment without a fallback URL. */
export function getApiBaseUrl() {
  return import.meta.env.VITE_API_BASE_URL?.trim() ?? "";
}

/** Join a relative API path to the configured base URL. @param {string} path */
export function apiUrl(path) {
  const baseUrl = getApiBaseUrl().replace(/\/$/, "");
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  return `${baseUrl}${normalizedPath}`;
}

/** Make a mocked API request; live networking is deliberately disabled. */
export async function apiRequest(path, options = {}) {
  if (import.meta.env.VITE_USE_MOCKS !== "true") {
    throw new Error("Live API calls are disabled for the F0 mock-only build.");
  }

  const response = await fetch(apiUrl(path), {
    ...options,
    headers: { "Content-Type": "application/json", ...options.headers },
  });

  if (!response.ok) {
    throw new Error(`Mock API request failed with status ${response.status}.`);
  }

  return response.json();
}
