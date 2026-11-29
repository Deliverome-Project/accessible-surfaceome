import path from "node:path";
import { readFileSync, statSync } from "node:fs";

export interface PromptDef {
  id: string;
  label: string;
  /** Path relative to the repo root (one level above ``viewer/``). */
  rel: string;
  /** Short description of where this prompt sits in the pipeline. */
  blurb?: string;
}

export interface PromptGroup {
  id: string;
  label: string;
  description: string;
  prompts: PromptDef[];
}

export interface TocItem {
  level: number;
  text: string;
  slug: string;
}

export interface LoadedPrompt extends PromptDef {
  body: string;
  size_bytes: number;
  source_path: string;
  toc: TocItem[];
}

export interface LoadedGroup {
  id: string;
  label: string;
  description: string;
  prompts: LoadedPrompt[];
}

/** One collapsible top-level section of a prompt body. `heading` is the
 *  raw markdown heading line (e.g. "## Schema fields"); `markdown` is that
 *  heading PLUS everything under it up to the next top-level heading. */
export interface PromptSection {
  slug: string;
  title: string;
  markdown: string;
}

/** GitHub-ish slugger: lowercased, non-alphanumerics → `-`, collapsed runs. */
export function slugify(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^\w\s-]/g, "")
    .trim()
    .replace(/[\s_-]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

/** A line that looks like a fenced-code DELIMITER: starts with ``` and
 *  carries only an optional info string (no further backticks). */
function looksLikeFence(line: string): boolean {
  return /^\s*```+[^`]*$/.test(line.trimEnd());
}

/** Per-line "is inside a real code block" flags. A fence is only honored
 *  when it actually CLOSES — an opener with no matching closer is treated
 *  as ordinary text. This is what stops a prose line that merely *starts*
 *  with a wrapped "```json block. No prose…" (the methods-builder prompt)
 *  from opening a code block that swallows every heading after it: that
 *  "fence" never closes, so we don't enter code state at all. */
function codeLineMask(lines: string[]): boolean[] {
  const mask = new Array<boolean>(lines.length).fill(false);
  let i = 0;
  while (i < lines.length) {
    if (looksLikeFence(lines[i])) {
      // Look for a closing fence.
      let j = i + 1;
      while (j < lines.length && !looksLikeFence(lines[j])) j++;
      if (j < lines.length) {
        // Balanced block [i..j] — mark the fence lines + their interior.
        for (let k = i; k <= j; k++) mask[k] = true;
        i = j + 1;
        continue;
      }
      // No closer — this opener is just text; fall through.
    }
    i++;
  }
  return mask;
}

/** Escape ORPHAN fenced-code openers (a ```-fence line whose matching closer
 *  is missing) so react-markdown / CommonMark renders them as the literal prose
 *  the author wrote, instead of opening a code block that swallows the rest of
 *  the chunk. `codeLineMask` already classifies which fence lines are real
 *  (balanced) vs orphan; we only neutralize the orphans, leaving genuine code
 *  blocks untouched.
 *
 *  This handles the methods-builder hazard: a prose sentence wraps so a
 *  ``` run lands at the start of a line — e.g.
 *      A JSON ARRAY (top-level `[...]`) of `MethodObservation` rows. ONE fenced
 *      ```json block. No prose around it.
 *  CommonMark would read line 2 as a fence opener (info string
 *  "json block. No prose around it.") that never closes, hiding the text and
 *  cutting the sentence off at "ONE fenced". Escaping the leading backtick run
 *  (`\``) drops it back to inline prose; CommonMark renders `\`` as a literal
 *  backtick, so the visible characters are exactly what the author typed.
 *  Closed/real fences keep their backticks and stay code blocks. */
export function neutralizeOrphanFences(md: string): string {
  const lines = md.split("\n");
  const inCode = codeLineMask(lines);
  let changed = false;
  for (let i = 0; i < lines.length; i++) {
    if (!inCode[i] && looksLikeFence(lines[i])) {
      // Escape only the leading run of backticks; keep the info string intact.
      lines[i] = lines[i].replace(/^(\s*)(`+)/, (_m, ws: string, ticks: string) =>
        ws + ticks.replace(/`/g, "\\`"));
      changed = true;
    }
  }
  return changed ? lines.join("\n") : md;
}

function extractToc(body: string): TocItem[] {
  // Match `#` … `######` headings, but skip lines inside fenced code blocks.
  const lines = body.split("\n");
  const inCode = codeLineMask(lines);
  const out: TocItem[] = [];
  const seenSlugs = new Map<string, number>();
  for (let li = 0; li < lines.length; li++) {
    const line = lines[li];
    if (inCode[li]) continue;
    const m = /^(#{1,6})\s+(.+?)\s*$/.exec(line);
    if (!m) continue;
    const level = m[1].length;
    // Only TOC level 1-3 — anything deeper is detail noise.
    if (level > 3) continue;
    const text = m[2].replace(/`/g, "");
    const base = slugify(text);
    const count = (seenSlugs.get(base) || 0) + 1;
    seenSlugs.set(base, count);
    const slug = count === 1 ? base : `${base}-${count - 1}`;
    out.push({ level, text, slug });
  }
  return out;
}

/** The shallowest heading level in a prompt body, EXCLUDING the H1 title
 *  (which duplicates the card heading). Prompts vary — some open H1 + H2,
 *  some are already H2-rooted — so the "top" tier is computed per prompt. */
function topHeadingLevel(items: TocItem[]): number | null {
  const body = items.filter((i) => i.level > 1);
  if (body.length === 0) return null;
  return Math.min(...body.map((i) => i.level));
}

/** Flat top-level outline: one entry per top-tier heading, no nesting,
 *  no expand control. Deeper sub-headings are intentionally omitted — the
 *  reader pops into a section from here and the section's own content
 *  carries the detail. */
export function flatToc(items: TocItem[]): TocItem[] {
  const top = topHeadingLevel(items);
  if (top == null) return [];
  return items.filter((i) => i.level === top);
}

/** Split a prompt's markdown into top-level sections so each can render as a
 *  collapsed <details>. Lines before the first top-level heading (the H1
 *  title + any intro) are returned as a `preamble` rendered open, above the
 *  collapsible sections. Fenced code blocks are respected so a `##` inside a
 *  ``` block never starts a false section. */
export function splitIntoSections(
  body: string,
  toc: TocItem[],
): { preamble: string; sections: PromptSection[] } {
  const top = topHeadingLevel(toc);
  const lines = body.split("\n");
  if (top == null) return { preamble: body, sections: [] };

  const headingRe = new RegExp(`^#{${top}}\\s+(.+?)\\s*$`);
  const inCode = codeLineMask(lines);
  const preamble: string[] = [];
  const sections: PromptSection[] = [];
  let cur: { title: string; buf: string[] } | null = null;
  const seen = new Map<string, number>();

  for (let li = 0; li < lines.length; li++) {
    const line = lines[li];
    const m = !inCode[li] ? headingRe.exec(line) : null;
    if (m) {
      if (cur) {
        const base = slugify(cur.title.replace(/`/g, ""));
        const n = (seen.get(base) || 0) + 1;
        seen.set(base, n);
        sections.push({
          slug: n === 1 ? base : `${base}-${n - 1}`,
          title: cur.title.replace(/`/g, ""),
          markdown: cur.buf.join("\n"),
        });
      }
      cur = { title: m[1], buf: [line] };
    } else if (cur) {
      cur.buf.push(line);
    } else {
      preamble.push(line);
    }
  }
  if (cur) {
    const base = slugify(cur.title.replace(/`/g, ""));
    const n = (seen.get(base) || 0) + 1;
    seen.set(base, n);
    sections.push({
      slug: n === 1 ? base : `${base}-${n - 1}`,
      title: cur.title.replace(/`/g, ""),
      markdown: cur.buf.join("\n"),
    });
  }
  return { preamble: preamble.join("\n"), sections };
}

function loadPrompt(def: PromptDef): LoadedPrompt | null {
  const abs = path.join(process.cwd(), "..", def.rel);
  try {
    const raw = readFileSync(abs, "utf-8");
    const stat = statSync(abs);
    // Strip dev-facing changelog notes from headings (e.g. "(post-2026-05-16
    // expansion)") — they document the source's edit history for maintainers,
    // not readers of this user-facing page. The source .md files keep them, so
    // the reproducibility-governed prompt corpus is untouched.
    const body = raw.replace(/[ \t]*\(post-\d{4}-\d{2}-\d{2}[^)]*\)/g, "");
    return {
      ...def,
      body,
      size_bytes: stat.size,
      source_path: def.rel,
      toc: extractToc(body),
    };
  } catch {
    return null;
  }
}

export function loadGroup(group: PromptGroup): LoadedGroup {
  return {
    id: group.id,
    label: group.label,
    description: group.description,
    prompts: group.prompts
      .map(loadPrompt)
      .filter((p): p is LoadedPrompt => p != null),
  };
}
