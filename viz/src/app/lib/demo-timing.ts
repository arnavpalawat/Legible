// Pure timing math for the demo replay player. No imports so it can be
// sanity-checked from plain node.

export const DEFAULT_DEMO_SPEED = 50;
export const MAX_DEMO_GAP_MS = 4000;

/** Sanitize the file's speed factor; anything non-positive or non-finite falls back to the default. */
export function effectiveSpeed(speed: unknown): number {
  return typeof speed === "number" && Number.isFinite(speed) && speed > 0 ? speed : DEFAULT_DEMO_SPEED;
}

/**
 * Wall-clock delay (ms) between two recorded messages whose timestamps are in
 * seconds: (tNext - tPrev) / speed, never negative, clamped so dead time in
 * the recording never stalls the demo.
 */
export function replayGapMs(
  tPrev: number,
  tNext: number,
  speed: unknown = DEFAULT_DEMO_SPEED,
  maxGapMs: number = MAX_DEMO_GAP_MS,
): number {
  const dt = Number.isFinite(tNext - tPrev) ? tNext - tPrev : 0;
  const ms = (Math.max(0, dt) * 1000) / effectiveSpeed(speed);
  return Math.min(ms, maxGapMs);
}

/** Progress 0..1 of the message at `index` along the recording's timeline. */
export function replayProgress(times: number[], index: number): number {
  if (times.length === 0 || index < 0) return 0;
  const i = Math.min(index, times.length - 1);
  const t0 = times[0];
  const span = times[times.length - 1] - t0;
  if (!(span > 0)) return (i + 1) / times.length;
  return Math.min(1, Math.max(0, (times[i] - t0) / span));
}
