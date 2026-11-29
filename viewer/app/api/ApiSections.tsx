import { PRESETS, INDUCTION_SUBS } from "../../lib/catalog-presets";
import { PRESET_PSEUDOCODE } from "./endpoints";
import styles from "./page.module.css";

/** Catalog presets — the saved-filter shortlists the catalog
 *  toolbar ships (Canonical / Likely / Cell-state induced /
 *  Cell-type restricted). Documented here because they
 *  represent a stable contract for downstream consumers
 *  (Zenodo deposit, partner pipelines) — the predicates are
 *  versioned in source and the membership is rebuildable
 *  from a record's `filters` block alone. The chip-level UI
 *  in the catalog is one consumer; the deposit's
 *  deep-dive-preset-membership.tsv is another. */
export function PresetsSection() {
  return (
    <section className={styles.presets} id="presets">
      <h2 className="h-data-section">Catalog presets</h2>
      <p className={styles.presetsLede}>
        Pure predicates over a record&apos;s{" "}
        <code className={styles.code}>filters</code> block (the
        shortlist the toolbar at <code className={styles.code}>/</code>{" "}
        uses). Source of truth lives at{" "}
        <a
          className={styles.extLink}
          href="https://github.com/Deliverome-Project/accessible-surfaceome/blob/main/viewer/lib/catalog-presets.ts"
          target="_blank"
          rel="noopener noreferrer"
        >
          <code className={styles.code}>viewer/lib/catalog-presets.ts</code>
        </a>
        ; the same predicates back the{" "}
        <code className={styles.code}>
          deep-dive-preset-membership.tsv
        </code>{" "}
        export in the Zenodo deposit so a reanalyst can verify
        membership without re-implementing the rule.
      </p>
      <dl className={styles.presetList}>
        {PRESETS.filter((p) => p.key !== "all").map((p) => (
          <div key={p.key} className={styles.presetCard}>
            <dt className={styles.presetLabel}>{p.label}</dt>
            <dd className={styles.presetBody}>
              <p className={styles.presetDesc}>{p.description}</p>
              <pre className={styles.presetCode}>
                <code>{PRESET_PSEUDOCODE[p.key]}</code>
              </pre>
            </dd>
          </div>
        ))}
        <div className={styles.presetSubSection}>
          <p className={`label-mono ${styles.presetSubHead}`}>
            When &ldquo;Cell-state induced&rdquo; is active, the
            catalog reveals sub-axes by{" "}
            <code className={styles.code}>induction_trigger</code>:
          </p>
          {INDUCTION_SUBS.map((s) => (
            <div key={s.key} className={styles.presetCardSmall}>
              <dt className={styles.presetLabel}>{s.label}</dt>
              <dd className={styles.presetBody}>
                <p className={styles.presetDesc}>{s.description}</p>
              </dd>
            </div>
          ))}
        </div>
      </dl>
    </section>
  );
}

export function ApiFootnotes() {
  return (
    <footer className={styles.footnotes}>
      <p>
        <span className="label-mono">Caching ·</span>{" "}
        <code className={styles.code}>Cache-Control: max-age=60</code>{" "}
        (60 s) for list and index endpoints (
        <code className={styles.code}>/v1</code>,{" "}
        <code className={styles.code}>/v1/health</code>,{" "}
        <code className={styles.code}>/v1/genes</code>,{" "}
        <code className={styles.code}>/v1/catalog</code>,{" "}
        <code className={styles.code}>/v1/releases</code>, …), per-gene
        triage, catalog rows, tag sites and the{" "}
        <code className={styles.code}>.md</code> briefs;{" "}
        <code className={styles.code}>max-age=86400</code> (one day) for
        per-gene records, evidence ledgers, benchmark, orthologs,
        internalization and the TSV exports;{" "}
        <code className={styles.code}>max-age=31536000, immutable</code>{" "}
        (one year) for revision bodies and DOI-published releases.
        Not-found responses cache for 60 s. Build-time consumers should use{" "}
        <code className={styles.code}>cache: &quot;force-cache&quot;</code>{" "}
        so the response is baked into the static artifact. If a
        server-side lookup used to enrich the record hiccups, the
        response still ships 200 but carries{" "}
        <code className={styles.code}>X-Surfaceome-Degraded</code> (a
        comma-separated list of the fields that may be stale/null) and{" "}
        <code className={styles.code}>Cache-Control: no-store</code> —
        retry rather than caching it yourself.
      </p>
      <p id="rate-limits">
        <span className="label-mono">Rate limits ·</span> Reads are
        rate-limited per client IP. The limits are generous — they
        exist to bound cost under abuse, not to gate access — and
        tighter on the heavy endpoints (
        <code className={styles.code}>/v1/catalog</code>, every{" "}
        <code className={styles.code}>*.tsv</code> export, and{" "}
        <code className={styles.code}>/v1/releases/{"{version}"}</code>
        ). <code className={styles.code}>/v1/health</code> is never
        limited. Over the limit, the API answers{" "}
        <code className={styles.code}>429</code> with{" "}
        <code className={styles.code}>{`{"error":"rate_limited"}`}</code>{" "}
        and <code className={styles.code}>Retry-After: 60</code> — wait
        that long before retrying. For bulk work, pace requests (a
        couple per second is plenty), prefer the TSV exports or{" "}
        <code className={styles.code}>/v1/catalog</code> over
        thousands of per-gene calls, and send an identifying{" "}
        <code className={styles.code}>User-Agent</code>.
      </p>
      <p>
        <span className="label-mono">Cite &amp; licence ·</span> Cite
        the preprint,{" "}
        <a
          className={styles.extLink}
          href="https://doi.org/10.64898/2026.10.18.759859"
          target="_blank"
          rel="noopener noreferrer"
        >
          doi:10.64898/2026.10.18.759859
        </a>
        . Data served by this API is{" "}
        <a
          className={styles.extLink}
          href="https://creativecommons.org/publicdomain/zero/1.0/"
          target="_blank"
          rel="noopener noreferrer"
        >
          CC0 1.0
        </a>
        : cite the data concept DOI{" "}
        <a
          className={styles.extLink}
          href="https://doi.org/10.5281/zenodo.20805383"
          target="_blank"
          rel="noopener noreferrer"
        >
          10.5281/zenodo.20805383
        </a>{" "}
        (or a numbered release&apos;s version DOI, listed by{" "}
        <code className={styles.code}>/v1/releases</code>). The code,
        including this Worker and site, is MIT —{" "}
        <a
          className={styles.extLink}
          href="https://doi.org/10.5281/zenodo.22116981"
          target="_blank"
          rel="noopener noreferrer"
        >
          10.5281/zenodo.22116981
        </a>
        . See{" "}
        <a className={styles.extLink} href="/reproducibility/">
          Data and code availability
        </a>
        .
      </p>
      <p>
        <span className="label-mono">Schema ·</span> Per-gene records
        validate against the{" "}
        <code className={styles.code}>SurfaceomeRecord</code>{" "}
        Pydantic schema at{" "}
        <code className={styles.code}>
          src/accessible_surfaceome/tools/_shared/models/
        </code>{" "}
        in the source repo. Fields not present in older records are
        absent on the wire — use optional-chaining when reading.
      </p>
      <p>
        <span className="label-mono">Sizes ·</span> The{" "}
        <code className={styles.code}>~size</code> on each endpoint is an
        approximate response size computed from live D1 row counts and{" "}
        <code className={styles.code}>LENGTH(...)</code> sums (
        <code className={styles.code}>/v1/meta/sizes</code>), baked in at
        build time so it refreshes on each deploy rather than being
        hand-maintained. Variable-length text is summed exactly; JSON/TSV
        structural overhead is estimated.
      </p>
      <p>
        <span className="label-mono">For agents ·</span> Start at{" "}
        <code className={styles.code}>/v1</code> (a self-describing
        index of every endpoint) or download the skill above. The site
        root also serves an{" "}
        <a className={styles.code} href="/llms.txt">
          llms.txt
        </a>{" "}
        that links the API, the skill, and the per-gene record + Markdown
        mirror.
      </p>
      <p>
        <span className="label-mono">Source ·</span> Worker code at{" "}
        <code className={styles.code}>
          cloudflare/workers/surfaceome_api/src/index.js
        </code>
        ; D1 schema at{" "}
        <code className={styles.code}>
          cloudflare/d1_public_schema.sql
        </code>
        .
      </p>
    </footer>
  );
}
