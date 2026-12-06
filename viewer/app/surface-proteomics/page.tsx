import { readFileSync } from "node:fs";
import path from "node:path";
import type { Metadata } from "next";
import { Shell } from "../../components/Shell/Shell";
import { StudiesExplorer } from "../../components/StudiesExplorer/StudiesExplorer";
import { TierPill } from "../../components/StudiesExplorer/TierPill";
import { countedTotals } from "../../lib/surface-proteomics-server";
import {
  DOWNLOADS,
  isCounted,
  METHOD_CLASS_LABEL,
  OVERLAP_ALLOWANCE_PTS,
  OVERLAP_SCREEN,
  AUROC_RESCUE,
  STATUS_HELP,
  STATUS_ORDER,
  TIER_HELP,
  TIER_ORDER,
  type ArmStatus,
  type MethodClass,
  type StudyIndex,
  ANNOTATION_SELECTED_METHODS,
  IMPUTED_NOT_HELD,
  statusShortLabel,
} from "../../lib/surface-proteomics";
import styles from "./page.module.css";

export const metadata: Metadata = {
  title: "Surface proteomics data — Surfaceome",
  description:
    "Published human cell-surface proteomics studies, with method, cell type, " +
    "review status and the proteins each detected. Compare and intersect the " +
    "protein lists of two or more studies.",
};

const METHOD_HELP: Record<MethodClass, string> = {
  intact_cell:
    "Proteins are tagged on living, unbroken cells (biotinylation, glycan capture, proximity labeling), so a tag can only reach what faces outward. This is the only method family we count as evidence that a protein is reachable from outside the cell.",
  fractionation:
    "Cells are broken open and membranes are purified. This shows that a protein is membrane-associated, including on internal membranes, not that it is exposed on the outer surface.",
};

const sentence = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);


/**
 * /surface-proteomics/ — the S3E8 study compendium, linked from
 * deliverome.org's Open Data menu rather than the viewer's own nav. The
 * study index is baked in at build time;
 * the per-protein presence shards are fetched in the browser only when a
 * reader opens a study's protein list or compares studies.
 */
export default function SurfaceProteomicsPage() {
  const index = JSON.parse(
    readFileSync(
      path.join(process.cwd(), "public", "data", "surface-proteomics", "studies.json"),
      "utf8",
    ),
  ) as StudyIndex;

  const counted = index.arms.filter(isCounted);
  const countedPapers = new Set(counted.map((a) => a.publication)).size;
  const countByStatus = (s: ArmStatus) => index.arms.filter((a) => a.status === s).length;
  // The same totals with the opt-in other conditions, so the headline shows both rules.
  const withOther = countedTotals(true);

  return (
    <Shell>
      <section className={`${styles.page} page-width`}>
        <header className={styles.head}>
          <h1 className={`h-data ${styles.title}`}>Surface proteomics data</h1>
          <p className={styles.lede}>
            Which proteins have published experiments actually found on the
            outside of human cells? We collected {index.n_arms} datasets from {index.n_publications} cell-surface
            proteomics papers and matched every reported protein to its UniProt
            accession. <strong>{countedPapers} publications</strong> ({counted.length} datasets)
            pass our quality review (see &ldquo;How to interpret these datasets&rdquo;)
            and count as surface evidence; together they detect{" "}
            <strong>{index.n_accessions_admitted.toLocaleString("en-US")} proteins</strong>.
            The other {index.n_arms - counted.length} datasets are listed for completeness
            and marked as not counted.
          </p>
          <p className={styles.lede}>
            Those totals count each study&apos;s baseline samples only. The{" "}
            {countByStatus("perturbed")} other-condition datasets (senescent, infected, knockout,
            treated or diseased samples of the same studies) are not counted by default. Counting
            the {withOther.datasets - counted.length} whose study&apos;s baseline dataset passes review
            gives <strong>{withOther.datasets} datasets</strong> from {withOther.papers} papers
            detecting <strong>{withOther.proteins.toLocaleString("en-US")} proteins</strong>; the
            &ldquo;Also count other conditions&rdquo; switch below applies that rule to the study table and
            every view.
          </p>
          <p className={styles.scope}>
            The compendium covers whole-surface measurements: labeling of exposed proteins on intact cells, and membrane fractionation. It does not include targeted membrane enrichment of chosen proteins, such as proximity labeling around a single bait, antibody or affinity pulldowns, or lists restricted to a target panel.
          </p>
          <p className={styles.downloads}>
            <strong>Download:</strong>{" "}
            <a href={DOWNLOADS.matrix} download>
              every protein × dataset (TSV, {index.n_accessions.toLocaleString("en-US")} rows)
            </a>{" "}
            ·{" "}
            <a href={DOWNLOADS.datasets} download>
              dataset details (TSV, {index.n_arms} rows)
            </a>{" "}
            ·{" "}
            <a href={DOWNLOADS.methods} download>
              methods and source detail (TSV, {index.n_arms} rows)
            </a>
          </p>
        </header>

        <details className={styles.key}>
          <summary className={styles.keySummary}>
            How to interpret these datasets{" "}
            <span className={styles.keyHint}>
              what counts as surface evidence, methods, scores and Surfaceome tiers
            </span>
          </summary>
          <section className={styles.review} aria-labelledby="quality-review">
          <h2 id="quality-review" className={styles.reviewTitle}>
            What our quality review checks
          </h2>
          <p className={styles.reviewLede}>
            A dataset counts as surface evidence only if it passes all five checks, judged
            from each paper&apos;s methods section and supplementary tables. The reading is
            AI-assisted and still under review; report an error to{" "}
            <a href="mailto:surfaceome-viewer@deliverome.org">surfaceome-viewer@deliverome.org</a>.
          </p>
          <ol className={styles.checks}>
            <li>
              <strong>Human cells or tissue.</strong> Non-human proteins and samples are
              excluded before anything else.
            </li>
            <li>
              <strong>Labeled on intact, living cells.</strong> The tag (biotin, glycan
              capture, proximity label) went on before the cells were broken open, so it
              could only reach proteins facing outward. Membrane fractionation and labels
              that reach inside the cell fail this check.{" "}
              <span className={styles.fails}>{countByStatus("comparator")} datasets → Membrane fraction</span>
            </li>
            <li>
              <strong>Mostly surface proteins, not background.</strong> An intact-cell
              dataset counts when at least {Math.round(OVERLAP_SCREEN * 100)}% of its
              protein list is established surface proteins (Canonical or Likely in our
              Surfaceome; a random set of human proteins scores about 15%, and a list
              within {OVERLAP_ALLOWANCE_PTS} points below 20% counts as Provisional).
              Because deep mass spectrometry picks up a long tail of faint intracellular
              carry-over, a quantitative dataset under 20% still counts when its
              length-corrected intensities or spectral counts rank established surface
              proteins above background (within-dataset AUROC at least{" "}
              {AUROC_RESCUE.toFixed(2)}, auto-calibrated against unlabeled membrane
              preparations so the combined rule passes no more membrane preps than the
              20% list screen does). Using ranks rather than a linear signal sum keeps a
              few hyper-abundant cytosolic or ER proteins from skewing the score and works
              consistently across DDA, DIA, TMT and spectral-count tables. When the
              authors pre-filtered their list to annotated surface proteins, the bar is
              raised to match — though such a list is not counted either way, so the
              raised bar only decides whether it lands here or under &ldquo;Pre-filtered
              by surface annotation&rdquo; below.{" "}
              <span className={styles.fails}>
                {countByStatus("below_screen")} datasets → High background
              </span>
            </li>
            <li>
              <strong>Readable per protein.</strong> The published table has to say which
              proteins were detected. Tables that pool conditions with no separable baseline,
              or where the baseline sample can&apos;t be identified, fail. {IMPUTED_NOT_HELD}{" "}
              <span className={styles.fails}>{countByStatus("held")} datasets → Held</span>
            </li>
            <li>
              <strong>Not pre-filtered by surface annotation.</strong>{" "}
              {ANNOTATION_SELECTED_METHODS}{" "}
              <span className={styles.fails}>
                {countByStatus("annotation_selected")} datasets → Pre-filtered by surface annotation
              </span>
            </li>
          </ol>
          <p className={styles.reviewLede}>
            Datasets that pass are <strong>Core</strong> ({countByStatus("core")}), or{" "}
            <strong>Provisional</strong> ({countByStatus("provisional")}) when they pass with a
            caveat, such as sitting within two points of the {Math.round(OVERLAP_SCREEN * 100)}%
            list bar or having no no-label control. Both count.
          </p>
          <p className={styles.reviewLede}>
            A study counts only its baseline samples: untreated, wild-type, uninfected or
            healthy. When it also measured the same cells after a change of state (senescence,
            infection, a knockout, a drug, a disease), that condition is listed as its own{" "}
            <strong>Other condition</strong> dataset ({countByStatus("perturbed")}), not
            counted by default. A reader can switch on &ldquo;Also count other conditions&rdquo;,
            which counts one only when its study&apos;s baseline dataset passes review. A condition is not listed when the published table reports every protein in
            every sample, as multiplexed tables do, because it would only repeat the baseline
            list.
          </p>
        </section>
          <p className={styles.snapshot}>
            Data snapshot <code>{index.snapshot}</code>, built {index.generated_at}.
          </p>
          <div className={styles.keyGrid}>
            <section>
              <h2 className={styles.keyHead}>Method</h2>
              <dl className={styles.defs}>
                {(Object.keys(METHOD_HELP) as MethodClass[])
                  .filter((m) => index.arms.some((a) => a.method_class === m))
                  .map((m) => (
                  <div key={m}>
                    <dt>
                      <span className={`${styles.swatch} ${styles[`sw_${m}`]}`} aria-hidden="true" />
                      {METHOD_CLASS_LABEL[m]}
                    </dt>
                    <dd>{METHOD_HELP[m]}</dd>
                  </div>
                ))}
              </dl>
            </section>
            <section>
              <h2 className={styles.keyHead}>Review status</h2>
              <dl className={styles.defs}>
                {STATUS_ORDER.map((s) => (
                  <div key={s}>
                    <dt>
                      {statusShortLabel(s)}{" "}
                      <span className={s === "core" || s === "provisional" ? styles.yes : styles.no}>
                        {s === "core" || s === "provisional" ? "counted" : "not counted"}
                      </span>{" "}
                      <span className={styles.n}>{countByStatus(s)} datasets</span>
                    </dt>
                    <dd>{sentence(STATUS_HELP[s].replace(/^[^:]+:\s*/, ""))}</dd>
                  </div>
                ))}
              </dl>
            </section>
            <section>
              <h2 className={styles.keyHead}>Scores</h2>
              <dl className={styles.defs}>
                <div>
                  <dt>Surface overlap</dt>
                  <dd>
                    How much of a study&apos;s protein list is Canonical or Likely in our
                    Surfaceome. A clean intact-cell experiment scores high; one swamped by
                    intracellular contamination scores low. Datasets need at least{" "}
                    {Math.round(OVERLAP_SCREEN * 100)}% of their proteins (the tick; or
                    Provisional within {OVERLAP_ALLOWANCE_PTS} points below it, light bar),
                    or—when per-protein amounts are published—length-corrected amounts that
                    rank established surface proteins above background (AUROC at least{" "}
                    {AUROC_RESCUE.toFixed(2)}, marked &ldquo;AUROC&rdquo;).
                  </dd>
                </div>
                <div>
                  <dt>Counted publications</dt>
                  <dd>
                    For a protein, how many of the {countedPapers} unique counted publications
                    detected it (counting each paper once even when it contributes several
                    arms). Independent detections across multiple papers on intact cells are
                    strong evidence that the protein is surface-exposed in at least some cell
                    types.
                  </dd>
                </div>
              </dl>
            </section>
            <section>
              <h2 className={styles.keyHead}>Surfaceome tier</h2>
              <dl className={styles.defs}>
                {TIER_ORDER.map((t) => (
                  <div key={t}>
                    <dt>
                      <TierPill tier={t} withTitle={false} />
                    </dt>
                    <dd>{TIER_HELP[t]}</dd>
                  </div>
                ))}
              </dl>
            </section>
          </div>
        </details>

        <StudiesExplorer index={index} />
      </section>
    </Shell>
  );
}
