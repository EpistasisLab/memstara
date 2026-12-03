// To trace how this module is used, follow its import in ../index.html.
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./index.css";
import "./readability.css";
import "./workspace-layout.css";

// The browser mounts the workspace here. App connects the active panels to the shared stores.
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
