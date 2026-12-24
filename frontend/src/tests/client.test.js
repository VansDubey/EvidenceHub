import { afterEach, describe, expect, it, vi } from "vitest";
import { apiRequest, apiUrl, getApiBaseUrl } from "../api/client.js";

describe("API base URL configuration", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("reads the base URL from Vite environment configuration", () => {
    vi.stubEnv("VITE_API_BASE_URL", "https://api.example.test/v1/");
    expect(getApiBaseUrl()).toBe("https://api.example.test/v1/");
    expect(apiUrl("/topics")).toBe("https://api.example.test/v1/topics");
  });

  it("does not invent a fallback backend URL", () => {
    vi.stubEnv("VITE_API_BASE_URL", "");
    expect(apiUrl("topics")).toBe("/topics");
  });

  it("serves topic fixtures through MSW", async () => {
    vi.stubEnv("VITE_API_BASE_URL", "http://localhost:8000/api/v1");
    vi.stubEnv("VITE_USE_MOCKS", "true");
    const result = await apiRequest("/topics");
    expect(result.total).toBe(5);
    expect(result.items.map((topic) => topic.gene_name)).toEqual([
      "BRCA1",
      "CFTR",
      "EGFR",
      "HBB",
      "TP53",
    ]);
  });

  it("marks yearly trend fixtures as synthetic and includes unknown-year counts", async () => {
    vi.stubEnv("VITE_API_BASE_URL", "http://localhost:8000/api/v1");
    vi.stubEnv("VITE_USE_MOCKS", "true");
    const result = await apiRequest("/topics/1/trends");
    expect(result.is_synthetic).toBe(true);
    expect(result.unknown_year_count).toBe(90);
    expect(result.unknown_year_by_topic).toHaveLength(1);
    expect(result.items).toHaveLength(5);
  });

  it("returns a synthetic generic MeSH fixture for the selected topic", async () => {
    vi.stubEnv("VITE_API_BASE_URL", "http://localhost:8000/api/v1");
    vi.stubEnv("VITE_USE_MOCKS", "true");
    const result = await apiRequest("/topics/1/mesh");
    expect(result.is_synthetic).toBe(true);
    expect(result.items).toEqual([
      { topic_id: 1, term: "MeSH term A", count: 12 },
      { topic_id: 1, term: "MeSH term B", count: 8 },
      { topic_id: 1, term: "MeSH term C", count: 5 },
    ]);
  });

  it("blocks requests when mock mode is disabled", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    await expect(apiRequest("/topics")).rejects.toThrow("Live API calls are disabled");
  });
});
