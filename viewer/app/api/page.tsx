import path from "node:path";
import { readFileSync, statSync } from "node:fs";
import type { Metadata } from "next";
import { Shell } from "../../components/Shell/Shell";
import { ENDPOINT_GROUPS, formatBytes, type SizeEntry } from "./endpoints";
import { ApiFootnotes, PresetsSection } from "./ApiSections";
import styles from "./page.module.css";

export const metadata: Metadata = {
  title: "API — Surfaceome",
  description:
    "Public read-only HTTP API at api.deliverome.org/surfaceome/v1/* " +
    "plus a downloadable agent skill that documents the endpoints.",
};

const DEFAULT_API_BASE = "https://api.deliverome.org/surfaceome";

/**
 * Fetches approximate per-endpoint response sizes from the Worker's
 * /v1/meta/sizes (which derives them from live D1 row counts + LENGTH
 * sums) AT BUILD TIME. The page is statically exported, so these bake
 * into the HTML and refresh on each deploy — no client runtime needed.
 * Mirrors the loader's base-resolution convention: `local`/empty
 * SURFACEOME_API_BASE (offline CI smoke) skips the fetch and the badges
 * are simply omitted. Any network/parse failure degrades the same way.
 */
async function loadEndpointSizes(): Promise<Record<string, SizeEntry>> {
  const base = (process.env.SURFACEOME_API_BASE ?? DEFAULT_API_BASE).trim();
  if (!base || base.toLowerCase() === "local") return {};
  try {
    const res = await fetch(`${base}/v1/meta/sizes`, { cache: "force-cache" });
    if (!res.ok) return {};
    const data = (await res.json()) as { endpoints?: Record<string, SizeEntry> };
    return data.endpoints ?? {};
  } catch {
    return {};
  }
}

/**
 * Loads the skill markdown that ships under viewer/public/ so the
 * page can show its frontmatter (name + description) alongside the
 * download button. Reading at build time keeps the page server-only
 * and gives us file size + line count for the meta strip.
 */
function loadSkillMeta(): { name: string; description: string; size_bytes: number; line_count: number } | null {
  const abs = path.join(process.cwd(), "public", "surfaceome-api.skill.md");
  try {
    const body = readFileSync(abs, "utf-8");
    const stat = statSync(abs);
    const frontmatter = body.match(/^---\n([\s\S]*?)\n---/);
    let name = "surfaceome-api";
    let description = "";
    if (frontmatter) {
      const nameMatch = frontmatter[1].match(/^name:\s*(.+)$/m);
      const descMatch = frontmatter[1].match(/^description:\s*(.+(?:\n  .+)*)/m);
      if (nameMatch) name = nameMatch[1].trim();
      if (descMatch) description = descMatch[1].replace(/\n\s+/g, " ").trim();
    }
    return {
      name,
      description,
      size_bytes: stat.size,
      line_count: body.split("\n").length,
    };
  } catch {
    return null;
  }
}

export default async function ApiPage() {
  const skill = loadSkillMeta();
  const sizes = await loadEndpointSizes();

  return (
    <Shell>
      <section className={`${styles.page} page-width`}>
        <header className={styles.head}>
          <h1 className={`h-data ${styles.title}`}>
            Public read-only HTTP API
          </h1>
          <p className={styles.lede}>
            Every page on this site reads from{" "}
            <code className={styles.code}>
              api.deliverome.org/surfaceome/v1/*
            </code>
            , a Cloudflare Worker backed by a public D1 mirror of the
            project&apos;s annotation database. No authentication and
            CORS open to all origins; generous per-IP rate limits
            apply (see{" "}
            <a className={styles.extLink} href="#rate-limits">
              Rate limits
            </a>{" "}
            below).
          </p>
        </header>

        <section className={styles.skill}>
          <h2 className="h-data-section">Agent skill</h2>
          <p className={styles.skillBody}>
            A Markdown skill file documents the endpoints in the
            Anthropic skill format (
            <code className={styles.code}>name</code>{" "}
            /{" "}
            <code className={styles.code}>description</code>{" "}
            frontmatter plus instructions). Drop it into{" "}
            <code className={styles.code}>~/.claude/skills/</code> and
            an agent can call the API without further prompting.
          </p>
          {skill ? (
            <div className={styles.skillCard}>
              <div className={styles.skillMeta}>
                <p className={styles.skillName}>{skill.name}</p>
                <p className={styles.skillSize}>
                  {skill.line_count.toLocaleString()} lines ·{" "}
                  {(skill.size_bytes / 1024).toFixed(1)} KB · Markdown
                </p>
              </div>
              <p className={styles.skillDesc}>{skill.description}</p>
              <a
                className={styles.downloadBtn}
                href="/surfaceome-api.skill.md"
                download
              >
                Download skill ↓
              </a>
            </div>
          ) : (
            <p className={styles.empty}>
              Skill file is missing from the build — file an issue.
            </p>
          )}
        </section>

        <section className={styles.endpoints}>
          <h2 className="h-data-section">Endpoints</h2>
          {ENDPOINT_GROUPS.map((group) => (
            <div key={group.label} className={styles.endpointGroup}>
              <h3 className={styles.groupLabel}>{group.label}</h3>
              <p className={styles.groupBlurb}>{group.blurb}</p>
              <ul className={styles.endpointList}>
                {group.endpoints.map((e) => (
                  <li
                    key={e.path}
                    id={e.anchor}
                    className={styles.endpoint}
                  >
                    <p className={styles.endpointLine}>
                      <span className={styles.method}>{e.method}</span>
                      <code className={styles.endpointPath}>{e.path}</code>
                      {(() => {
                        const s = e.sizeKey ? sizes[e.sizeKey] : undefined;
                        const label = s ? formatBytes(s.bytes) : "";
                        if (!label) return null;
                        return (
                          <span
                            className={styles.endpointSize}
                            title={`Approx response size${s?.note ? ` (${s.note})` : ""} · computed from D1 at build`}
                          >
                            {s?.approx ? "~" : ""}
                            {label}
                          </span>
                        );
                      })()}
                    </p>
                    <p className={styles.endpointSummary}>{e.summary}</p>
                    {e.curl ? (
                      <pre className={styles.curl}>
                        <code>{e.curl}</code>
                      </pre>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </section>

        <PresetsSection />

        <ApiFootnotes />
      </section>
    </Shell>
  );
}
