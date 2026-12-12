import type { ReactNode } from "react";

// A small, safe Markdown subset for the assistant's replies: paragraphs, lists, headings, **bold**, `code`
// and [links](https://...). Renders React elements only, never HTML strings. Only https links become links.
function inline(text: string, key: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)\s]+\))/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const t = m[0];
    const k = `${key}-${i++}`;
    if (t.startsWith("**")) out.push(<strong key={k} className="font-semibold text-ink">{t.slice(2, -2)}</strong>);
    else if (t.startsWith("`")) out.push(<code key={k} className="rounded bg-paper px-1 py-0.5 font-mono text-[0.85em]">{t.slice(1, -1)}</code>);
    else {
      const lm = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(t)!;
      let href: string | undefined;
      try { const u = new URL(lm[2]); if (u.protocol === "https:") href = u.toString(); } catch { /* not a URL */ }
      out.push(href
        ? <a key={k} href={href} target="_blank" rel="noopener noreferrer" className="text-accent underline decoration-accent/30 underline-offset-2 hover:decoration-accent">{lm[1]}</a>
        : lm[1]);
    }
    last = m.index + t.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const LIST = /^\s*([-*•]|\d+[.)])\s+/;

export function Markdown({ text }: { text: string }) {
  // Blocks: blank-line separated, and a run of list lines inside a paragraph becomes its own block.
  const blocks: string[] = [];
  for (const para of text.replace(/\r/g, "").split(/\n{2,}/)) {
    let run: string[] = [];
    let runIsList: boolean | undefined;
    for (const line of para.split("\n")) {
      if (!line.trim()) continue;
      const isList = LIST.test(line);
      if (runIsList !== undefined && isList !== runIsList) { blocks.push(run.join("\n")); run = []; }
      run.push(line);
      runIsList = isList;
    }
    if (run.length) blocks.push(run.join("\n"));
  }
  return (
    <div className="space-y-2.5 text-[15px] leading-relaxed text-ink-soft">
      {blocks.map((block, bi) => {
        const lines = block.split("\n").filter((l) => l.trim() !== "");
        if (!lines.length) return null;
        if (lines.every((l) => LIST.test(l))) {
          const ordered = /^\s*\d/.test(lines[0]);
          const items = lines.map((l, li) => <li key={li} className="pl-1">{inline(l.replace(LIST, ""), `${bi}-${li}`)}</li>);
          return ordered
            ? <ol key={bi} className="list-decimal space-y-1 pl-5 marker:text-faint">{items}</ol>
            : <ul key={bi} className="list-disc space-y-1 pl-5 marker:text-faint">{items}</ul>;
        }
        if (/^#{1,4}\s/.test(lines[0])) {
          return (
            <div key={bi}>
              <p className="font-semibold text-ink">{inline(lines[0].replace(/^#+\s*/, ""), `${bi}-h`)}</p>
              {lines.slice(1).map((l, li) => <p key={li}>{inline(l, `${bi}-${li}`)}</p>)}
            </div>
          );
        }
        return <p key={bi}>{lines.map((l, li) => <span key={li}>{li > 0 && <br />}{inline(l, `${bi}-${li}`)}</span>)}</p>;
      })}
    </div>
  );
}
