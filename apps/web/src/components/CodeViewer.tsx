"use client";

import Editor, { type OnMount } from "@monaco-editor/react";
import { useEffect, useRef } from "react";

import "@/lib/monaco";
import type { Finding } from "@/lib/types";

type Props = {
  path: string;
  language: string;
  content: string;
  findings: Finding[];
  focusLine?: number;
};

type EditorInstance = Parameters<OnMount>[0];

/** Read-only Monaco view with per-finding line highlights (doc 06: redacted content only). */
export function CodeViewer({ path, language, content, findings, focusLine }: Props) {
  const editorRef = useRef<EditorInstance | null>(null);
  const decorations = useRef<{ clear(): void } | null>(null);

  const decorate = () => {
    const ed = editorRef.current;
    if (!ed) return;
    decorations.current?.clear();
    decorations.current = ed.createDecorationsCollection(
      findings.map((f) => {
        const kind = f.verification_status === "uncertain" ? "uncertain" : f.severity;
        return {
          range: { startLineNumber: f.start_line, startColumn: 1, endLineNumber: f.end_line, endColumn: 1 },
          options: {
            isWholeLine: true,
            className: `cg-line-${kind}`,
            glyphMarginClassName: "cg-glyph",
            hoverMessage: { value: `**${f.severity.toUpperCase()}** ${f.title}` },
          },
        };
      }),
    );
  };

  // Re-apply highlights whenever the finding set changes.
  useEffect(decorate, [findings]);

  useEffect(() => {
    if (focusLine && editorRef.current) {
      editorRef.current.revealLineInCenter(focusLine);
      editorRef.current.setSelection({
        startLineNumber: focusLine, startColumn: 1, endLineNumber: focusLine, endColumn: 1,
      });
    }
  }, [focusLine, path]);

  return (
    <div className="code">
      <Editor
        height="62vh"
        path={path}
        language={language === "python" ? "python" : language === "typescript" ? "typescript" : "javascript"}
        value={content}
        theme="vs-dark"
        options={{
          readOnly: true,
          domReadOnly: true,
          minimap: { enabled: false },
          glyphMargin: true,
          scrollBeyondLastLine: false,
          fontSize: 13,
          renderValidationDecorations: "off",
        }}
        onMount={(ed) => {
          editorRef.current = ed;
          decorate();
          if (focusLine) ed.revealLineInCenter(focusLine);
        }}
      />
    </div>
  );
}
