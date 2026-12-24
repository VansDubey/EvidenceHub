import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  test: {
    environment: "jsdom",
    setupFiles: "./src/tests/setup.js",
    env: {
      VITE_USE_MOCKS: "true",
      VITE_API_BASE_URL: "http://localhost:8000/api/v1",
    },
    coverage: { reporter: ["text", "html"] },
  },
});
