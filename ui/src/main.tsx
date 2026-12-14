import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles/global.css";
import { installZoomShortcuts } from "./desktop";

const removeZoomShortcuts = installZoomShortcuts();
if (import.meta.hot && removeZoomShortcuts) import.meta.hot.dispose(removeZoomShortcuts);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
