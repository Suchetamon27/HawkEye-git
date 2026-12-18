import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { SignalCursor } from "./components/Cursor";
import "./style.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <SignalCursor />
    <App />
  </StrictMode>,
);
