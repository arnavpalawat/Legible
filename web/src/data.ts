import { useEffect, useState } from "react";
import type { Bilt, Index, Proof, Report } from "./types";

const base = import.meta.env.BASE_URL;
const cache = new Map<string, Promise<unknown>>();

function getJSON<T>(path: string): Promise<T> {
  if (!cache.has(path)) {
    cache.set(path, fetch(`${base}data/${path}`).then((r) => {
      if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
      return r.json();
    }));
  }
  return cache.get(path) as Promise<T>;
}

export const assetUrl = (slug: string, file: string) => `${base}data/${slug}/${file}`;

type State<T> = { data: T | null; error: string | null };

function useJSON<T>(path: string | null): State<T> {
  const [state, set] = useState<State<T>>({ data: null, error: null });
  useEffect(() => {
    if (!path) {
      set({ data: null, error: null });
      return;
    }
    let live = true;
    set({ data: null, error: null });
    getJSON<T>(path).then(
      (data) => live && set({ data, error: null }),
      (e: Error) => live && set({ data: null, error: e.message }),
    );
    return () => { live = false; };
  }, [path]);
  return state;
}

export const useIndex = () => useJSON<Index>("index.json");
export const useReport = (slug: string | null) => useJSON<Report>(slug ? `${slug}/report.json` : null);
/** Only stores with a tested fix have proof.json; the rest resolve to an error, which callers treat as "none". */
/** The pay-with-Bilt benchmark; an error (no file) means the Agent-ready screen leaves the section out. */
export const useBilt = () => useJSON<Bilt>("bilt.json");
export const useProof =(slug: string | null) => useJSON<Proof>(slug ? `${slug}/proof.json` : null);

// Formatting: the numbers are the data's; these only round for display.
export const fmtTokens = (n: number) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : `${Math.round(n)}`);
export const fmtSeconds = (s: number) => `${s.toFixed(1)}s`;
export const fmtUsd = (n: number) => `$${n < 1 ? n.toFixed(2) : n.toFixed(2)}`;
export const fmtTurns = (n: number) => (Number.isInteger(n) ? `${n}` : n.toFixed(1));
export const ratio = (a: number, b: number) => (b ? a / b : 0);

export { useLiveReport } from "./live";
