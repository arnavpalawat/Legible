import type { Box, Click, Fix, Report, Section, Step } from "../../types";

export const PANE_GAP = 16;
export const PANE_INSET = 8;
export const INSPECT_ZOOM = 1.6;

export type LocatedClick = Click & {
  index: number;
};

export type LocatedFix = Fix & {
  bbox: Box;
  rank: number;
};

export interface PageModel {
  width: number;
  height: number;
  sections: Section[];
  boundaries: number[];
  clicks: LocatedClick[];
  fixes: LocatedFix[];
}

export interface Viewport {
  width: number;
  height: number;
  pane: number;
  scale: number;
  top: number;
  left: number;
}

export interface SourceRange {
  start: number;
  end: number;
}

export const EMPTY_VIEWPORT: Viewport = {
  width: 0,
  height: 0,
  pane: 0,
  scale: 0,
  top: 0,
  left: 0,
};

export function clamp(value: number, min: number, max: number) {
  return Math.max(min, Math.min(value, Math.max(min, max)));
}

export function usableBox(
  box: Box | null | undefined,
  width: number,
  height: number,
): box is Box {
  return (
    !!box &&
    Number.isFinite(box.x) &&
    Number.isFinite(box.y) &&
    Number.isFinite(box.w) &&
    Number.isFinite(box.h) &&
    box.w > 0 &&
    box.h > 0 &&
    box.x < width &&
    box.y < height &&
    box.x + box.w > 0 &&
    box.y + box.h > 0
  );
}

function containsBox(parent: Box, child: Box) {
  return (
    parent.x <= child.x &&
    parent.y <= child.y &&
    parent.x + parent.w >= child.x + child.w &&
    parent.y + parent.h >= child.y + child.h &&
    parent.w * parent.h > child.w * child.h
  );
}

/**
 * Keep the outer section structure on the rail, including the first level
 * below a document-sized wrapper. Nested controls remain in the navigator.
 */
function sectionBoundaries(
  sections: Section[],
  width: number,
  height: number,
) {
  const structural = sections.filter(({ bbox }) => {
    if (bbox.w >= width * 0.95 && bbox.h >= height * 0.95) return false;

    return !sections.some(({ bbox: parent }) => {
      if (parent.w >= width * 0.95 && parent.h >= height * 0.95) {
        return false;
      }

      return containsBox(parent, bbox);
    });
  });

  return [...new Set(structural.map(({ bbox }) => bbox.y))]
    .filter((y) => y > 0 && y < height)
    .sort((a, b) => a - b);
}

export function createPageModel(report: Report): PageModel | null {
  const { width, height } = report.images;

  if (
    !width ||
    !height ||
    !Number.isFinite(width) ||
    !Number.isFinite(height) ||
    width <= 0 ||
    height <= 0
  ) {
    return null;
  }

  const sections = report.sections.filter(({ bbox }) =>
    usableBox(bbox, width, height),
  );

  // Keep original indices: PageFocus.index addresses report.agent.clicks,
  // not the filtered or page-ordered list.
  const clicks = report.agent.clicks
    .map((click, index) => ({ ...click, index }))
    .filter(({ bbox }) => usableBox(bbox, width, height))
    .sort((a, b) => a.bbox.y - b.bbox.y || a.index - b.index);

  const fixes: LocatedFix[] = [];

  report.fixes.forEach((fix, index) => {
    if (usableBox(fix.bbox, width, height)) {
      fixes.push({ ...fix, bbox: fix.bbox, rank: index + 1 });
    }
  });

  return {
    width,
    height,
    sections,
    boundaries: sectionBoundaries(sections, width, height),
    clicks,
    fixes,
  };
}

export function measureViewport(
  width: number,
  height: number,
  sourceWidth: number,
  inspect: boolean,
): Viewport {
  const pane = Math.max(1, (width - PANE_GAP - 2 * PANE_INSET) / 2);
  const scale = (pane / sourceWidth) * (inspect ? INSPECT_ZOOM : 1);

  return { width, height, pane, scale, top: 0, left: 0 };
}

export function sourceRange(view: Viewport, overscan = 0): SourceRange {
  if (!view.scale) return { start: 0, end: 0 };

  return {
    start: Math.max(0, (view.top - view.height * overscan) / view.scale),
    end: (view.top + view.height * (1 + overscan)) / view.scale,
  };
}

export function intersectsRange(box: Box, range: SourceRange) {
  return box.y + box.h >= range.start && box.y <= range.end;
}

export function isVisible(box: Box, view: Viewport) {
  return (
    intersectsRange(box, sourceRange(view)) &&
    (box.x + box.w) * view.scale >= view.left &&
    box.x * view.scale <= view.left + view.pane
  );
}

export function scaledBox(box: Box, scale: number) {
  return {
    left: box.x * scale,
    top: box.y * scale,
    width: box.w * scale,
    height: box.h * scale,
  };
}

export function sourcePoint(
  localX: number,
  localY: number,
  view: Viewport,
  page: PageModel,
) {
  if (
    !view.scale ||
    localY < 0 ||
    localY >= view.height ||
    localX < PANE_INSET
  ) {
    return null;
  }

  const firstX = localX - PANE_INSET;
  const secondX = firstX - view.pane - PANE_GAP;

  const x =
    firstX >= 0 && firstX < view.pane
      ? firstX
      : secondX >= 0 && secondX < view.pane
        ? secondX
        : null;

  if (x === null) return null;

  const sourceX = (x + view.left) / view.scale;
  const sourceY = (localY + view.top) / view.scale;

  if (sourceX >= page.width || sourceY >= page.height) return null;

  return { x: sourceX, y: sourceY };
}

/**
 * Strictly smaller replaces the current candidate. Equal-area candidates
 * retain their source order, independently of the section's supplied idx.
 */
export function sectionAt(
  sections: Section[],
  x: number,
  y: number,
): Section | null {
  let result: Section | null = null;
  let smallest = Infinity;

  for (const section of sections) {
    const box = section.bbox;

    if (
      x < box.x ||
      y < box.y ||
      x > box.x + box.w ||
      y > box.y + box.h
    ) {
      continue;
    }

    const area = box.w * box.h;

    if (area < smallest) {
      smallest = area;
      result = section;
    }
  }

  return result;
}

export function clickLabel(click: Click) {
  return click.text.trim() || "Browser click";
}

export function hasRecordedClicks(report: Report) {
  return (
    report.agent.click_steps > 0 ||
    report.agent.clicks.length > 0 ||
    report.agent.runs.some(
      (run) =>
        run.channel === "browser" &&
        run.steps.some(
          (step) =>
            step.channel === "browser" &&
            (Boolean(step.clicked.trim()) ||
              /(?:^|_)click(?:$|_)/i.test(step.tool)),
        ),
    )
  );
}

function isPageRead(step: Step) {
  return (
    /(?:^|_)(snapshot|read_page)(?:$|_)/i.test(step.tool) ||
    /^read (?:the )?page\b/i.test(step.label)
  );
}

function isDirectPlanNavigation(step: Step, checkout: string) {
  if (!/(?:^|_)(navigate|open_url)(?:$|_)/i.test(step.tool)) {
    return false;
  }

  const destination = step.url_after.trim();

  if (!destination) return false;

  return (
    (Boolean(checkout.trim()) && destination === checkout.trim()) ||
    /(?:\/checkout\/|\/plans?\/|\/plan_[a-z0-9]+)/i.test(destination) ||
    /\bopen (?:the )?plan page\b/i.test(step.label)
  );
}

/**
 * Do not explain an absence of clicks from the run outcome alone.
 * Require an actual read followed by a direct plan navigation.
 */
export function hasDirectPlanNavigation(report: Report) {
  if (hasRecordedClicks(report)) return false;

  return report.agent.runs.some((run) => {
    if (run.channel !== "browser") return false;

    let read = false;

    for (const step of run.steps) {
      if (step.channel !== "browser") continue;
      if (isPageRead(step)) read = true;
      if (read && isDirectPlanNavigation(step, run.checkout)) return true;
    }

    return false;
  });
}

export function noClicksMessage(report: Report) {
  return hasRecordedClicks(report)
    ? "AI shoppers clicked, but the page positions weren’t saved."
    : "AI shoppers didn’t click on this page.";
}
