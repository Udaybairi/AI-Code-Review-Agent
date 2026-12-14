"use client";

import { useEffect, useRef, useState } from "react";

import { API_URL, api } from "./api";

export type LiveEvent = { seq: number; type: string; payload: Record<string, unknown> };
export type LiveState = {
  status: string;
  stage: string | null;
  nodes: Record<string, "running" | "done">;
  agents: Record<string, { done: number; total: number | null; failed: number }>;
  tools: Record<string, { findings: number; status: string }>;
  degraded: string | null;
  error: string | null;
  connection: "connecting" | "live" | "polling" | "closed";
};

const TERMINAL = new Set(["completed", "failed", "cancelled"]);

function reduce(s: LiveState, ev: LiveEvent): LiveState {
  const p = ev.payload ?? {};
  switch (ev.type) {
    case "review.status":
      return { ...s, status: String(p.status ?? s.status) };
    case "node.started":
      return { ...s, stage: String(p.node), nodes: { ...s.nodes, [String(p.node)]: "running" } };
    case "node.completed":
      return { ...s, nodes: { ...s.nodes, [String(p.node)]: "done" } };
    case "static.tool_completed":
      return {
        ...s,
        tools: {
          ...s.tools,
          [String(p.tool)]: { findings: Number(p.findings ?? 0), status: String(p.status) },
        },
      };
    case "agent.progress": {
      const prev = s.agents[String(p.agent)] ?? { done: 0, total: null, failed: 0 };
      return {
        ...s,
        agents: {
          ...s.agents,
          [String(p.agent)]: {
            done: Math.max(prev.done, Number(p.done ?? 0)),
            total: (p.total as number | null) ?? prev.total,
            failed: Number(p.failed ?? prev.failed),
          },
        },
      };
    }
    case "review.degraded":
      return { ...s, degraded: String(p.reason) };
    case "review.completed":
      return { ...s, status: "completed" };
    case "review.failed":
      return { ...s, status: "failed", error: String(p.error ?? "error") };
    default:
      return s;
  }
}

/**
 * Live progress: WebSocket with a single-use ticket; on disconnect, reconnect with
 * `after_seq` (server replays from review_events); after repeated failures fall back to
 * polling GET /events (doc 06 §3).
 */
export function useReviewEvents(reviewId: string, initialStatus: string): LiveState {
  const [state, setState] = useState<LiveState>({
    status: initialStatus,
    stage: null,
    nodes: {},
    agents: {},
    tools: {},
    degraded: null,
    error: null,
    connection: "connecting",
  });
  const lastSeq = useRef(0);
  const statusRef = useRef(initialStatus);

  useEffect(() => {
    let stopped = false;
    let ws: WebSocket | null = null;
    let failures = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const apply = (ev: LiveEvent) => {
      if (ev.seq && ev.seq <= lastSeq.current) return;
      if (ev.seq) lastSeq.current = ev.seq;
      setState((s) => {
        const next = reduce(s, ev);
        statusRef.current = next.status;
        return next;
      });
    };

    const poll = async () => {
      if (stopped) return;
      setState((s) => ({ ...s, connection: "polling" }));
      try {
        const res = await api.events(reviewId, lastSeq.current);
        res.events.forEach((e) => apply(e));
        if (TERMINAL.has(res.status)) {
          setState((s) => ({ ...s, status: res.status, connection: "closed" }));
          return;
        }
      } catch {
        /* server waking up: keep polling */
      }
      timer = setTimeout(poll, 2000);
    };

    const connect = async () => {
      if (stopped) return;
      try {
        const { ticket } = await api.ticket(reviewId);
        const url = `${API_URL.replace(/^http/, "ws")}/api/v1/ws/reviews/${reviewId}?after_seq=${lastSeq.current}&ticket=${encodeURIComponent(ticket)}`;
        ws = new WebSocket(url);
      } catch {
        failures += 1;
        timer = setTimeout(failures > 3 ? poll : connect, 1500 * failures);
        return;
      }
      ws.onopen = () => {
        failures = 0;
        setState((s) => ({ ...s, connection: "live" }));
      };
      ws.onmessage = (msg) => {
        const ev = JSON.parse(msg.data) as LiveEvent;
        if (ev.type === "ping") {
          ws?.send(JSON.stringify({ type: "pong" }));
          return;
        }
        apply(ev);
      };
      ws.onclose = () => {
        if (stopped) return;
        if (TERMINAL.has(statusRef.current)) {
          setState((s) => ({ ...s, connection: "closed" }));
          return;
        }
        failures += 1;
        timer = setTimeout(failures > 3 ? poll : connect, 1000 * failures);
      };
    };

    if (TERMINAL.has(initialStatus)) {
      setState((s) => ({ ...s, connection: "closed" }));
    } else {
      void connect();
    }
    return () => {
      stopped = true;
      clearTimeout(timer);
      ws?.close();
    };
  }, [reviewId, initialStatus]);

  return state;
}
