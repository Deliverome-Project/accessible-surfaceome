/**
 * Labels, screening thresholds, counting rules, formatting, and pure stats
 * helpers for the surface-proteomics study compendium.
 */
import type {
  ArmStatus,
  CellGroup,
  MethodClass,
  PrefVerdict,
  PresenceEntry,
  RawFlag,
  StudyArm,
  TierCode,
} from "./types";

/** Every status, in the order the viewer lists them (counted first). */
export const STATUS_ORDER: ArmStatus[] = [
  "core",
  "provisional",
  "held",
  "below_screen",
  "annotation_selected",
  "comparator",
  "perturbed",
];

/** Wording for the sweep-v15 annotation_selected role, verbatim from the S3E8 review. */
export const ANNOTATION_SELECTED_LABEL = "Pre-filtered by surface annotation (shown, not counted)";
/** The same label where a "not counted" marker already sits beside it. */
export const statusShortLabel = (s: ArmStatus) =>
  s === "annotation_selected" ? "Pre-filtered by surface annotation" : STATUS_LABEL[s];
/** The status pill in a table row, where "not counted" and the reason
 *  ("author pre-filtered to …") sit right under it. */
export const statusPillLabel = (s: ArmStatus) =>
  s === "annotation_selected" ? "Pre-filtered" : STATUS_LABEL[s];
/** A dataset's own status label: as its status's, except the one comparator that is
 *  not a membrane fraction (an intact-cell label that reaches the inner side of the
 *  membrane), which "Membrane fraction" would misdescribe. */
export const INNER_SIDE_LABEL = "Inner-side labeling";
export function armStatusLabel(
  arm: Pick<StudyArm, "status" | "method_class">,
  form: "short" | "pill" = "short",
): string {
  if (arm.status === "comparator" && arm.method_class !== "fractionation") return INNER_SIDE_LABEL;
  return form === "pill" ? statusPillLabel(arm.status) : statusShortLabel(arm.status);
}
export const ANNOTATION_SELECTED_METHODS =
  "Pre-filtered by surface annotation (shown, not counted): the published table was already restricted to proteins annotated or predicted as surface or membrane proteins. Such a table cannot add a candidate or reveal a miss, and it would inflate the share of known surface proteins that the quality screen measures, so it is shown, cited only as support for proteins already in the reference, and never counted.";
/** Added to the held-arm wording with sweep-v15, verbatim. */
export const IMPUTED_NOT_HELD =
  "Imputed values alone do not hold an arm: when every row passed the authors' identification filters, presence in the study is counted (provisional), though per-sample detection is not available.";

export const CELL_GROUP_ORDER: CellGroup[] = [
  "blood_cancer",
  "solid_cancer",
  "immune",
  "neural",
  "stem_stromal",
  "other_normal",
  "multi",
];

export const CELL_GROUP_LABEL: Record<CellGroup, string> = {
  blood_cancer: "Blood cancers",
  solid_cancer: "Solid tumors",
  immune: "Immune cells",
  neural: "Neural cells",
  stem_stromal: "Stem & stromal",
  other_normal: "Other normal cells",
  multi: "Multi-cell-type atlases",
};

export const STATUS_LABEL: Record<ArmStatus, string> = {
  core: "Core",
  provisional: "Provisional",
  held: "Held",
  below_screen: "High background",
  annotation_selected: ANNOTATION_SELECTED_LABEL,
  comparator: "Membrane fraction",
  perturbed: "Other condition",
};

export const STATUS_HELP: Record<ArmStatus, string> = {
  core: "Core: intact-cell labeling that passes the surface screen: at least 20% of its protein list is Canonical or Likely Surfaceome proteins, or—for quantitative tables—its length-corrected signal ranks Canonical or Likely proteins above background (AUROC ≥ 0.56, calibrated against unlabeled membrane fractions). Counts as surface evidence.",
  provisional:
    "Provisional: intact-cell labeling that passes with a caveat: it sits within 2 points below the 20% list screen (18–20%), it has no no-label control, it was built from a partial author export, or its values are imputed (presence counted, per-sample detection not available). Counts as surface evidence.",
  held: "Held: the published table can't yet tell us which proteins were detected, for example conditions are pooled with no separable baseline. Listed, not counted.",
  below_screen:
    "High background: intact-cell labeling, but under the surface screen (under 20% of its protein list is Canonical or Likely Surfaceome proteins, and—when amounts are published—within-dataset AUROC is under 0.56), so it is mostly intracellular contamination. Listed, not counted.",
  annotation_selected: ANNOTATION_SELECTED_METHODS,
  comparator:
    "Membrane fraction: cells broken open and membranes purified, so it shows a protein is on a membrane (internal membranes included), not that it faces outward. Listed for comparison, not counted. One dataset here is instead an intact-cell label that reaches the inner side of the membrane, marked Inner-side labeling.",
  perturbed:
    "Other condition: the same study's samples after a change of state, such as senescence, infection, a knockout, a drug or a disease. Each study counts only its baseline (untreated, wild-type or healthy) samples; this list shows what was detected in the other condition. Listed, not counted by default; the \"Also count other conditions\" switch counts it when the study's baseline dataset is counted.",
};

/**
 * One-line meaning of each status, for the Status ⓘ. Rules from the S3E8
 * study (deliverome-analysis, s3e8-cross-method-surfaceome: README,
 * CALIBRATED_INCLUSION.md, FRACTIONATION.md).
 */
export const STATUS_DEFINITION: Record<ArmStatus, string> = {
  core: "Counted. Intact-cell labeling where at least 20% of its protein list is known surface proteins (Canonical or Likely), or—for quantitative tables—its length-corrected signal ranks known surface proteins above background (AUROC ≥ 0.56).",
  provisional:
    "Counted, with the caveat shown next to it: it falls within 2 points below the 20% list screen, it has no no-label control, it is a partial export, or its values are imputed (presence counted, per-sample detection not available).",
  held: "Shown, not counted until a data problem is resolved, such as pooled conditions or an unpublished sample map; the reason is shown next to it.",
  below_screen:
    "Shown, not counted: too little of it is known surface proteins (under 20% of its protein list and—when amounts are published—AUROC under 0.56, or under the higher bar for a pre-filtered list).",
  annotation_selected:
    "The published table was already restricted to proteins annotated or predicted as surface or membrane proteins; shown, never counted.",
  comparator:
    "Shown for comparison, never counted: a membrane fraction (or a label that reaches inside the cell) shows a protein is on a membrane, not that it faces outward.",
  perturbed:
    "Shown, not counted by default: a non-baseline condition (senescent, infected, knockout, treated or diseased samples) of a study whose baseline list is shown separately. The \"Also count other conditions\" switch counts it when that baseline is counted.",
};

export const METHOD_CLASS_LABEL: Record<MethodClass, string> = {
  intact_cell: "Intact-cell labeling",
  fractionation: "Membrane fractionation",
};

/** Viewer route of the study explorer (linked from deliverome.org's Open Data menu). */
export const STUDIES_PATH = "/surface-proteomics/";

export function studyHref(armIds: string[]): string {
  return armIds.length ? `${STUDIES_PATH}?arm=${armIds.map(encodeURIComponent).join(",")}` : STUDIES_PATH;
}

/** Surface-reference overlap a counted intact-cell arm must reach (the S3E8 screen). */
export const OVERLAP_SCREEN = 0.2;

/** Share of a dataset's length-corrected protein amount that must be Canonical or
 *  Likely when its table reports usable amounts (the S3E8 abundance screen; calibrated
 *  so it passes as many membrane preparations as the 20% list screen). Must match
 *  every arm's `abundance_cutoff`, which a test checks. */
export const ABUNDANCE_SCREEN = 0.25;

/** AUROC rescue: a quantitative dataset under the 20% protein-list screen still counts
 *  when its length-corrected amounts rank Canonical or Likely proteins above background
 *  at or above this AUROC. Auto-calibrated against the quantitative membrane-fractionation
 *  preparations so `list >= 20% OR AUROC >= AUROC_RESCUE` passes no larger a share of
 *  membrane preps than the 20% list screen passes of all of them. Must match every
 *  quantitative arm's `auroc_rescue_cutoff`. */
export const AUROC_RESCUE = 0.56;

/** The number a dataset was screened on, and the bar it had to reach. */
export function screenScore(arm: StudyArm): {
  value: number | null;
  cutoff: number;
  basis: "abundance" | "count";
} {
  if (arm.screen_basis === "abundance" && arm.abundance_share != null && arm.abundance_cutoff != null) {
    return { value: arm.abundance_share, cutoff: arm.abundance_cutoff, basis: "abundance" };
  }
  return { value: arm.reference_overlap, cutoff: OVERLAP_SCREEN, basis: "count" };
}
/** S3E8 admits an intact-cell list up to this many points below the screen, as Provisional only. */
export const OVERLAP_ALLOWANCE_PTS = 2;

export const TIER_LABEL: Record<TierCode | "none", string> = {
  canonical: "Canonical",
  likely: "Likely",
  low: "Low confidence",
  uncertain: "Uncertain",
  no: "Not surface",
  none: "Not deep-dived",
};

export function tierOf(e: PresenceEntry): TierCode | "none" {
  return e.t ?? "none";
}

export const TIER_ORDER: (TierCode | "none")[] = ["canonical", "likely", "low", "uncertain", "no", "none"];

export const TIER_HELP: Record<TierCode | "none", string> = {
  canonical:
    "Our high-confidence surface shortlist: the deep dive found direct evidence that the protein sits on the cell surface and is reachable from outside.",
  likely:
    "Surface on broader evidence than Canonical: accessible, but with a caveat such as a mostly intracellular pool or surface display only in some cell states.",
  low: "Below the Likely bar: the deep dive rated surface accessibility low or moderate, or the evidence is too thin for a shortlist.",
  uncertain: "The deep dive could not settle whether the protein reaches the surface.",
  no: "The deep dive judged the protein not accessible at the cell surface.",
  none: "No deep-dive record: our triage step did not put this protein forward as a surface candidate, so it has no gene page.",
};

/** "A", "B", … "Z", "AA" — short handles for selected studies in a comparison. */
export function letter(i: number): string {
  let s = "";
  let n = i;
  do {
    s = String.fromCharCode(65 + (n % 26)) + s;
    n = Math.floor(n / 26) - 1;
  } while (n >= 0);
  return s;
}

/** Percentage of counted publications detecting a protein (e.g. "83%", "<1%", "0%"). */
export function formatStudyPct(count: number, total: number): string {
  if (count <= 0 || total <= 0) return "0%";
  const pct = Math.round((100 * count) / total);
  return pct === 0 ? "<1%" : `${pct}%`;
}

/**
 * Where a protein detected in `k` counted publications ranks among every protein
 * any counted publication detected: the share with fewer detections, and the
 * median count. Null when the histogram is missing or `k` is 0.
 */
export function countedRank(
  hist: number[] | undefined,
  k: number,
): { below: number; total: number; median: number } | null {
  if (!hist || k < 1) return null;
  const total = hist.reduce((s, x) => s + x, 0);
  if (!total) return null;
  const below = hist.slice(1, k).reduce((s, x) => s + x, 0);
  let acc = 0;
  let median = 1;
  for (let i = 1; i < hist.length; i++) {
    acc += hist[i];
    if (acc >= total / 2) {
      median = i;
      break;
    }
  }
  return { below: below / total, total, median };
}

/** Share of a histogram (indexed by detection count, k = 0 included) strictly below `k`. */
export function shareBelow(hist: number[] | undefined, k: number): { below: number; total: number } | null {
  if (!hist) return null;
  const total = hist.reduce((s, x) => s + x, 0);
  if (!total) return null;
  return { below: hist.slice(0, k).reduce((s, x) => s + x, 0) / total, total };
}

/** Short wording for each raw-data audit flag. */
export const RAW_FLAG_LABEL: Record<RawFlag, string> = {
  raw_public: "raw files",
  raw_private_or_embargoed: "raw files, not yet released",
  processed_only: "processed files only, no raw files",
  accession_invalid: "printed accession doesn't resolve",
  raw_not_deposited: "raw data not deposited",
};

/** Labeling chemistry families, each with its own chip color. */
export const FAMILY_ORDER = [
  "biotin-amine",
  "glycoprotein-capture",
  "glycopeptide-capture",
  "peroxidase-proximity",
  "other-chemoproteomic",
  "membrane-fractionation",
] as const;

/** Whole-compendium downloads written by the build. */
export const DOWNLOADS = {
  matrix: `/data/surface-proteomics/surface_proteomics_matrix.tsv`,
  datasets: `/data/surface-proteomics/surface_proteomics_datasets.tsv`,
  methods: `/data/surface-proteomics/surface_proteomics_methods.tsv`,
};

/** "11,900" / "0.042" / "23.4": a value at three significant figures, readable. */
export function formatQuant(v: number): string {
  const a = Math.abs(v);
  if (a >= 1e6) return v.toExponential(2).replace("e+", "e");
  if (a >= 100) return Math.round(v).toLocaleString("en-US");
  return Number(v.toPrecision(3)).toString();
}

/** "92nd percentile". */
export function ordinalPct(p: number): string {
  const teen = p % 100 >= 11 && p % 100 <= 13;
  const suffix = teen ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[p % 10] ?? "th";
  return `${p}${suffix} percentile`;
}

/** Surface minus each reference (percentile points), their mean, and a verdict:
 *  at least +10 = surface-enriched, at most -10 = intracellular-carryover pattern. */
export function surfacePreference(p: PresenceEntry["p"]): {
  vsProcan: number | null;
  vsMembrane: number | null;
  mean: number | null;
  verdict: PrefVerdict | null;
} {
  if (!p) return { vsProcan: null, vsMembrane: null, mean: null, verdict: null };
  const [surf, membrane, procan] = p;
  const vsProcan = procan == null ? null : surf - procan;
  const vsMembrane = membrane == null ? null : surf - membrane;
  const parts = [vsProcan, vsMembrane].filter((x): x is number => x != null);
  const mean = parts.length ? Math.round(parts.reduce((a, b) => a + b, 0) / parts.length) : null;
  const verdict =
    mean == null ? null : mean >= 10 ? "enriched" : mean <= -10 ? "carryover" : "unclear";
  return { vsProcan, vsMembrane, mean, verdict };
}

export const PREF_LABEL: Record<PrefVerdict, string> = {
  enriched: "Surface-enriched",
  carryover: "Intracellular carryover pattern",
  unclear: "No clear difference",
};

export function isCounted(arm: StudyArm): boolean {
  return arm.status === "core" || arm.status === "provisional";
}

/**
 * The counting rule a page applies. By default it is `isCounted`: each study
 * counts only its baseline samples. A reader can opt in to also counting the
 * other conditions (senescent, infected, knockout, treated, diseased), and
 * then an other-condition arm counts only when its baseline arm is counted,
 * so the same lab, method and quality screen stand behind it. Other
 * conditions of held, high-background or comparator studies never count.
 */
export function countingRule(
  arms: readonly StudyArm[],
  includeOther: boolean,
): (arm: StudyArm) => boolean {
  if (!includeOther) return isCounted;
  const byId = new Map(arms.map((a) => [a.id, a]));
  return (arm) => {
    if (isCounted(arm)) return true;
    if (arm.status !== "perturbed" || !arm.parent) return false;
    const parent = byId.get(arm.parent);
    return parent ? isCounted(parent) : false;
  };
}

/** Other-condition arms that would count with the opt-in (their baseline is counted). */
export function countableOtherConditions(arms: readonly StudyArm[]): StudyArm[] {
  const counts = countingRule(arms, true);
  return arms.filter((a) => a.status === "perturbed" && counts(a));
}

/** URL parameter that turns the opt-in on (`?oc=1`), shared by the study
 *  table and the gene-page link into it. */
export const INCLUDE_OTHER_PARAM = "oc";

export const INCLUDE_OTHER_LABEL = "Also count other conditions";

/** Why the opt-in is off by default, for the toggle's tooltip. */
export function includeOtherHelp(nCountable: number, nOther: number): string {
  return (
    `Off by default. Each study counts only its baseline samples (untreated, wild-type or healthy cells). ` +
    `Switching this on also counts the same studies' other conditions, such as senescent, infected, knockout, ` +
    `drug-treated, differentiated or diseased samples, but only where the study's baseline dataset is itself counted: ` +
    `${nCountable} of the ${nOther} other-condition datasets qualify. Other conditions of held, high-background or ` +
    `comparator studies stay uncounted. The totals at the top of the Surface proteomics page are always baseline-only.`
  );
}

export function baseAccession(acc: string): string {
  return acc.trim().split("-")[0].toUpperCase();
}

/** Must match `shard_of` in scripts/build/build_surface_proteomics_studies.py. */
export function shardOf(acc: string, nShards: number): number {
  let h = 0;
  for (let i = 0; i < acc.length; i++) {
    h = (h * 31 + acc.charCodeAt(i)) % 1_000_003;
  }
  return h % nShards;
}

export function paperUrl(arm: StudyArm): string | null {
  if (arm.pmid) return `https://pubmed.ncbi.nlm.nih.gov/${arm.pmid}/`;
  if (arm.doi) return `https://doi.org/${arm.doi}`;
  return null;
}

/** Landing page for a ProteomeXchange / MassIVE / jPOST / PRIDE accession, or null. */
export function repositoryUrl(id: string): string | null {
  const v = id.trim();
  if (/^R?PXD\d+$/.test(v)) return `https://proteomecentral.proteomexchange.org/cgi/GetDataset?ID=${v}`;
  if (/^MSV\d+$/.test(v)) return `https://massive.ucsd.edu/ProteoSAFe/dataset.jsp?accession=${v}`;
  if (/^JPST\d+$/.test(v)) return `https://repository.jpostdb.org/entry/${v}`;
  return null;
}

/** How the viewer names a study: "George et al. 2026", surname only. */
export function shortCitation(arm: StudyArm): string {
  if (arm.citation) return arm.citation;
  // Older studies.json without `citation`: drop the initials, assume "et al.".
  const surname = (arm.first_author ?? "").trim().replace(/\s+[A-Z]{1,4}$/, "");
  return surname ? [`${surname} et al.`, arm.year].filter(Boolean).join(" ") : arm.name;
}
