import { useEffect, useRef, useState } from "react";
import type { Report } from "./types";

/** How the WebSocket URL is determined (in priority order):
 *  1. `?ws=ws://localhost:8765` URL parameter
 *  2. `VITE_WS_URL` environment variable
 *  When no URL is found, the hook returns null and the app uses static JSON. */
function wsUrl(): string | null {
  try {
    const params = new URLSearchParams(window.location.search);
    const fromUrl = params.get("ws");
    if (fromUrl) return fromUrl;
  } catch { /* SSR or missing URL */ }
  return import.meta.env.VITE_WS_URL || null;
}

interface LiveState {
  report: Report | null;
  connected: boolean;
  error: string | null;
}

/** Connects to the loop WebSocket server and returns a live-updating Report.
 *  Returns `{ report: null, connected: false }` when no WS URL is configured (static mode). */
export function useLiveReport(): LiveState {
  const url = useRef(wsUrl());
  const [state, setState] = useState<LiveState>({ report: null, connected: false, error: null });
  const wsRef = useRef<WebSocket | null>(null);
  const retryRef = useRef(1000); // exponential backoff starting at 1s

  useEffect(() => {
    if (!url.current) return;
    let alive = true;

    function connect() {
      if (!alive || !url.current) return;

      const ws = new WebSocket(url.current);
      wsRef.current = ws;

      ws.onopen = () => {
        if (!alive) return;
        retryRef.current = 1000;
        setState((s) => ({ ...s, connected: true, error: null }));
      };

      ws.onmessage = (ev) => {
        if (!alive) return;
        try {
          const data = JSON.parse(ev.data);
          if (data.report) {
            setState((s) => ({ ...s, report: data.report as Report }));
          }
        } catch { /* malformed JSON — skip */ }
      };

      ws.onclose = () => {
        if (!alive) return;
        wsRef.current = null;
        setState((s) => ({ ...s, connected: false }));
        // Reconnect with exponential backoff (cap at 30s)
        const delay = retryRef.current;
        retryRef.current = Math.min(delay * 2, 30_000);
        setTimeout(connect, delay);
      };

      ws.onerror = () => {
        if (!alive) return;
        setState((s) => ({ ...s, error: "WebSocket connection failed" }));
        ws.close();
      };
    }

    connect();

    return () => {
      alive = false;
      wsRef.current?.close();
      wsRef.current = null;
    };
  }, []);

  return state;
}
