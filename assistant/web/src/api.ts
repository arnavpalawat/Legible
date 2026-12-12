import { useEffect, useRef, useState } from "react";
import type { ChatEvent, Snapshot } from "./types";

const post = async (path: string, body: unknown) => {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error ?? `HTTP ${r.status}`);
  return r.json();
};

export const api = {
  chat: (text: string) => post("/api/chat", { text }),
  confirm: (id: string, approve: boolean) => post("/api/confirm", { id, approve }),
  reset: () => post("/api/reset", {}),
  status: async (sid: string) => {
    const r = await fetch(`/api/checkout/status?sid=${encodeURIComponent(sid)}`);
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error ?? `HTTP ${r.status}`);
    return r.json() as Promise<{ status: string; paid: boolean }>;
  },
  // The server redirects to Bilt's hosted page; the one-time launch code never touches this app's JavaScript.
  launch: (sid: string) => window.open(`/api/checkout/launch?sid=${encodeURIComponent(sid)}`, "_blank", "noopener,noreferrer"),
};

function reduce(events: ChatEvent[], ev: ChatEvent): ChatEvent[] {
  const last = events[events.length - 1];
  if (ev.type === "text" && last?.type === "text" && last.seg === ev.seg) {
    return [...events.slice(0, -1), { ...last, delta: last.delta + ev.delta }];
  }
  return [...events, ev];
}

export function useDemo() {
  const [state, setState] = useState<Snapshot | null>(null);
  const [events, setEvents] = useState<ChatEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const esRef = useRef<EventSource | null>(null);

  useEffect(() => {
    const es = new EventSource("/api/events");
    esRef.current = es;
    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);
    es.onmessage = (m) => {
      const msg = JSON.parse(m.data);
      if (msg.type === "hello") { setState(msg.state); setEvents(msg.events); }
      else if (msg.type === "state") setState(msg.state);
      else if (msg.type === "event") setEvents((e) => reduce(e, msg.event));
    };
    return () => es.close();
  }, []);

  return { state, events, connected };
}
