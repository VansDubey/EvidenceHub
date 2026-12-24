import { afterAll, afterEach, beforeAll } from "vitest";
import { cleanup } from "@testing-library/react";
import { clearAccessToken } from "../auth/session.js";
import { server } from "../mocks/server.js";

globalThis.ResizeObserver = class ResizeObserver {
  constructor(callback) {
    this.callback = callback;
  }

  observe() {
    this.callback([{ contentRect: { width: 640, height: 300 } }]);
  }
  unobserve() {}
  disconnect() {}
};

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => {
  cleanup();
  server.resetHandlers();
  clearAccessToken();
});
afterAll(() => server.close());
