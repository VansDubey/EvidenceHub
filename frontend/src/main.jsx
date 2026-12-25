import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App.jsx";
import "./styles/tokens.css";
import "./styles/layout.css";
import "./styles/overview.css";
import "./styles/articles.css";
import "./styles/dossiers.css";
import "./styles/chat.css";
import "./styles/quality.css";

async function startApp() {
  if (import.meta.env.VITE_USE_MOCKS === "true") {
    const { worker } = await import("./mocks/browser.js");
    await worker.start({ onUnhandledRequest: "error" });
  }

  ReactDOM.createRoot(document.getElementById("root")).render(
    <React.StrictMode>
      <App />
    </React.StrictMode>,
  );
}

startApp();
