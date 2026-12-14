"use client";

// Monaco is bundled with the app instead of loaded from a CDN: the code view then works
// on networks that block jsDelivr, and the CSP needs no third-party script origin.
// Only the editor core and three Monarch grammars are loaded (no language-service
// workers): the viewer is read-only and needs syntax highlighting, not IntelliSense.
import { loader } from "@monaco-editor/react";
import * as monaco from "monaco-editor/editor/editor.api";
import "monaco-editor/languages/definitions/javascript/register";
import "monaco-editor/languages/definitions/python/register";
import "monaco-editor/languages/definitions/typescript/register";

declare global {
  interface Window {
    MonacoEnvironment?: { getWorker: (id: string, label: string) => Worker };
  }
}

if (typeof window !== "undefined" && !window.MonacoEnvironment) {
  window.MonacoEnvironment = {
    getWorker: () =>
      new Worker(new URL("monaco-editor/editor/editor.worker.js", import.meta.url), {
        type: "module",
      }),
  };
}

loader.config({ monaco });

export {};
