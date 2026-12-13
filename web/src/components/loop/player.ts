// Replay clock. A replay shows the logged events one by one at a fixed beat per event type (model.beat), so the
// pacing is a replay speed, never a timing claim; the logged UTC times are shown where they matter (pre-registration).
// Live mode is the same clock following the head of a growing event list.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { countAt, timeline, type LoopEvent } from "./model";

export const SPEEDS = [1, 2, 4] as const;
export type Speed = (typeof SPEEDS)[number];

export function usePlayer(events: LoopEvent[], opts: { live: boolean; autoplay: boolean; speed: Speed; reduced: boolean }) {
  const { at, total } = useMemo(() => timeline(events), [events]);
  // reduced motion: open on the finished picture, paused; play and the scrubber still work when asked
  const [t, setT] = useState(() => (opts.reduced && !opts.live ? total : 0));
  const [playing, setPlaying] = useState(opts.autoplay && (!opts.reduced || opts.live));
  const [speed, setSpeed] = useState<Speed>(opts.speed);
  const tRef = useRef(0);
  tRef.current = t;

  const shown = opts.reduced && opts.live ? events.length : countAt(at, t);
  const end = total;

  useEffect(() => {
    if (!playing) return;
    let raf = 0;
    let prev = performance.now();
    const tick = (now: number) => {
      const dt = Math.min(250, now - prev); // a background tab does not skip ahead in one jump
      prev = now;
      setT((x) => {
        // live: when far behind the head, catch up so the screen never lags the run by more than ~6 s
        const lag = end - x;
        const boost = opts.live && lag > 6000 ? Math.max(1, lag / 3000) : 1;
        const next = Math.min(end, x + dt * speed * boost);
        return next;
      });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, speed, end, opts.live]);

  // a finished replay stops at the end; live keeps "playing" and waits for new events
  useEffect(() => {
    if (!opts.live && playing && t >= end && end > 0) setPlaying(false);
  }, [t, end, playing, opts.live]);

  const seek = useCallback((ms: number) => setT(Math.max(0, Math.min(end, ms))), [end]);
  const toggle = useCallback(() => {
    setPlaying((p) => {
      if (!p && !opts.live && tRef.current >= end) setT(0); // play at the end restarts
      return !p;
    });
  }, [end, opts.live]);
  /** Jump to the next/previous event that changes the picture (skips per-run events). */
  const step = useCallback(
    (dir: 1 | -1) => {
      const i = countAt(at, tRef.current) - 1;
      let j = i + dir;
      while (j > 0 && j < events.length - 1 && /\.run$|^budget$/.test(events[j].type)) j += dir;
      j = Math.max(0, Math.min(events.length - 1, j));
      if (events.length) setT(at[j]);
    },
    [at, events],
  );

  return { t: opts.reduced && opts.live ? end : t, end, at, shown, playing, setPlaying, toggle, speed, setSpeed, seek, step };
}
