import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import type { Box, Report } from "../../types";
import { useReducedMotion } from "../ui";
import {
  clamp,
  EMPTY_VIEWPORT,
  measureViewport,
  type PageModel,
  type Viewport,
} from "./geometry";

interface SavedPosition {
  y: number;
  centerX: number;
}

// A tab revisit can restore its page position without putting scroll
// coordinates in the route or retaining old report objects indefinitely.
const positions = new WeakMap<Report, SavedPosition>();

export interface JumpOptions {
  box?: Box;
  align?: number;
  direct?: boolean;
}

export type JumpTo = (sourceY: number, options?: JumpOptions) => void;

/**
 * Evaluate cubic-bezier(.2,.8,.2,1) on the time axis, rather than using
 * the curve parameter as elapsed time.
 */
function snapEase(progress: number) {
  let low = 0;
  let high = 1;

  for (let i = 0; i < 13; i += 1) {
    const t = (low + high) / 2;
    const p = 1 - t;
    const x = 3 * p * p * t * 0.2 + 3 * p * t * t * 0.2 + t * t * t;

    if (x < progress) low = t;
    else high = t;
  }

  const t = (low + high) / 2;
  const p = 1 - t;

  return 3 * p * p * t * 0.8 + 3 * p * t * t + t * t * t;
}

export function useViewport(
  report: Report,
  page: PageModel,
  inspect: boolean,
) {
  const scroller = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<Viewport>(EMPTY_VIEWPORT);
  const [emphasis, setEmphasis] = useState(0);

  const current = useRef<Viewport>(EMPTY_VIEWPORT);
  const previousZoom = useRef(inspect);
  const scrollFrame = useRef<number | null>(null);
  const animationFrame = useRef<number | null>(null);
  const reduceMotion = useReducedMotion();

  const cancelJump = useCallback(() => {
    if (animationFrame.current !== null) {
      cancelAnimationFrame(animationFrame.current);
      animationFrame.current = null;
    }
  }, []);

  const commit = useCallback(
    (next: Viewport) => {
      current.current = next;

      if (next.scale) {
        positions.set(report, {
          y: next.top / next.scale,
          centerX: (next.left + next.pane / 2) / next.scale,
        });
      }

      setView(next);
    },
    [report],
  );

  const readScroll = useCallback(() => {
    const element = scroller.current;
    const previous = current.current;

    if (!element || !previous.scale) return;

    const top = Math.max(0, element.scrollTop);
    const left = Math.max(0, element.scrollLeft);

    if (top === previous.top && left === previous.left) return;

    commit({ ...previous, top, left });
  }, [commit]);

  const scheduleRead = useCallback(() => {
    if (scrollFrame.current !== null) return;

    scrollFrame.current = requestAnimationFrame(() => {
      scrollFrame.current = null;
      readScroll();
    });
  }, [readScroll]);

  useLayoutEffect(() => {
    const element = scroller.current;
    if (!element) return;

    function measure() {
      if (!element) return;

      const width = element.clientWidth;
      const height = element.clientHeight;

      if (!width || !height) return;

      const previous = current.current;
      const zoomChanged = inspect !== previousZoom.current;
      const next = measureViewport(width, height, page.width, inspect);

      if (
        previous.width === next.width &&
        previous.height === next.height &&
        previous.scale === next.scale
      ) {
        return;
      }

      if (previous.scale !== next.scale) cancelJump();

      const saved = positions.get(report);

      // Resize keeps the top source coordinate. Zoom keeps the source
      // point at the center of the existing viewport under that center.
      const sourceY = previous.scale
        ? (previous.top + (zoomChanged ? previous.height / 2 : 0)) /
          previous.scale
        : (saved?.y ?? 0);

      const centerX = previous.scale
        ? (previous.left + previous.pane / 2) / previous.scale
        : (saved?.centerX ?? page.width / 2);

      next.top = clamp(
        sourceY * next.scale - (zoomChanged ? height / 2 : 0),
        0,
        page.height * next.scale - height,
      );

      next.left = clamp(
        centerX * next.scale - next.pane / 2,
        0,
        page.width * next.scale - next.pane,
      );

      previousZoom.current = inspect;

      // An old scroll event must not overwrite the new source anchor
      // before React has committed the resized document geometry.
      if (scrollFrame.current !== null) {
        cancelAnimationFrame(scrollFrame.current);
        scrollFrame.current = null;
      }

      commit(next);
    }

    measure();

    const observer = new ResizeObserver(measure);
    observer.observe(element);

    return () => observer.disconnect();
  }, [cancelJump, commit, inspect, page, report]);

  useLayoutEffect(() => {
    const element = scroller.current;
    const next = current.current;

    if (!element || !next.scale) return;

    // The document has its new physical height/width at this point.
    // Setting scroll offsets before that commit would clamp them against
    // the previous document, especially when entering Inspect.
    element.scrollTop = next.top;
    element.scrollLeft = next.left;

    readScroll();
  }, [view.width, view.height, view.scale, readScroll]);

  useEffect(() => {
    const element = scroller.current;
    if (!element) return;

    element.addEventListener("scroll", scheduleRead, { passive: true });
    element.addEventListener("wheel", cancelJump, { passive: true });
    element.addEventListener("touchstart", cancelJump, { passive: true });
    element.addEventListener("pointerdown", cancelJump);
    element.addEventListener("keydown", cancelJump);

    return () => {
      element.removeEventListener("scroll", scheduleRead);
      element.removeEventListener("wheel", cancelJump);
      element.removeEventListener("touchstart", cancelJump);
      element.removeEventListener("pointerdown", cancelJump);
      element.removeEventListener("keydown", cancelJump);

      cancelJump();

      if (scrollFrame.current !== null) {
        cancelAnimationFrame(scrollFrame.current);
        scrollFrame.current = null;
      }
    };
  }, [cancelJump, scheduleRead]);

  const jump = useCallback<JumpTo>(
    (sourceY, options = {}) => {
      const element = scroller.current;
      const viewport = current.current;

      if (!element || !viewport.scale || !Number.isFinite(sourceY)) {
        return;
      }

      cancelJump();

      const { box, align = 0.25, direct = false } = options;
      const startTop = element.scrollTop;
      const startLeft = element.scrollLeft;

      const targetTop = clamp(
        sourceY * viewport.scale - viewport.height * align,
        0,
        page.height * viewport.scale - viewport.height,
      );

      let targetLeft = startLeft;

      if (box) {
        const left = box.x * viewport.scale;
        const right = (box.x + box.w) * viewport.scale;

        if (left < startLeft || right > startLeft + viewport.pane) {
          targetLeft = clamp(
            ((box.x + box.w / 2) * viewport.scale) - viewport.pane / 2,
            0,
            page.width * viewport.scale - viewport.pane,
          );
        }
      }

      const distance = Math.abs(targetTop - startTop);
      const far = distance > viewport.height * 3;

      function write(top: number, left: number) {
        if (!element) return;
        element.scrollTop = top;
        element.scrollLeft = left;
        readScroll();
      }

      if (
        direct ||
        reduceMotion ||
        far ||
        (distance < 1 && Math.abs(targetLeft - startLeft) < 1)
      ) {
        write(targetTop, targetLeft);

        if (far && !direct && !reduceMotion) {
          setEmphasis((value) => value + 1);
        }

        return;
      }

      const began = performance.now();

      function tick(now: number) {
        const progress = clamp((now - began) / 240, 0, 1);
        const eased = progress === 1 ? 1 : snapEase(progress);

        write(
          startTop + (targetTop - startTop) * eased,
          startLeft + (targetLeft - startLeft) * eased,
        );

        if (progress < 1) {
          animationFrame.current = requestAnimationFrame(tick);
        } else {
          animationFrame.current = null;
        }
      }

      animationFrame.current = requestAnimationFrame(tick);
    },
    [cancelJump, page, readScroll, reduceMotion],
  );

  return {
    scroller,
    view,
    ready: view.scale > 0,
    jump,
    cancelJump,
    emphasis,
  };
}
