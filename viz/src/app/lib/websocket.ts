"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import type { LoopState } from "./mock-data";
import { mapReportToState } from "./report-state";

export { mapReportToState };

// --- WebSocket hook ---

const RECONNECT_BASE = 1000;
const RECONNECT_MAX = 30000;

export function useLoopSocket(wsUrl: string | null): {
  state: LoopState | null;
  connected: boolean;
  error: string | null;
} {
  const [state, setState] = useState<LoopState | null>(null);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const retriesRef = useRef(0);
  const wsRef = useRef<WebSocket | null>(null);
  const doneRef = useRef(false); // stop reconnecting after loop completes

  const connect = useCallback(() => {
    if (!wsUrl || doneRef.current) return;

    let ws: WebSocket;
    try {
      ws = new WebSocket(wsUrl);
    } catch (e) {
      setError(`Invalid WebSocket URL: ${wsUrl}`);
      console.error("WebSocket URL rejected:", wsUrl, e);
      return;
    }
    wsRef.current = ws;

    ws.onopen = () => {
      setConnected(true);
      setError(null);
      retriesRef.current = 0;
    };

    ws.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data as string) as Record<string, unknown>;
        const event = data.event as string;
        const report = data.report as Record<string, unknown> | undefined;
        if (!report) return; // pong or other non-report messages

        setState(mapReportToState(report, event, data));

        // Stop reconnecting once the loop is done
        if (event === "stop") {
          doneRef.current = true;
        }
      } catch {
        // ignore parse errors
      }
    };

    ws.onerror = () => {
      setError("WebSocket error");
    };

    ws.onclose = () => {
      setConnected(false);
      wsRef.current = null;

      // Don't reconnect if the loop finished
      if (doneRef.current) return;

      // Reconnect with exponential backoff
      const delay = Math.min(RECONNECT_BASE * 2 ** retriesRef.current, RECONNECT_MAX);
      retriesRef.current++;
      setTimeout(connect, delay);
    };
  }, [wsUrl]);

  useEffect(() => {
    if (!wsUrl) {
      setState(null);
      setConnected(false);
      setError(null);
      return;
    }

    connect();

    return () => {
      wsRef.current?.close();
      wsRef.current = null;
    };
  }, [wsUrl, connect]);

  return { state, connected, error };
}
