"use client";

import type {
  IsoformTopology,
  Orientation,
  OrthologEntry,
  ParalogEntry,
} from "../../../lib/surfaceome-types";
import { prettyEnum } from "../../../lib/enums";
import { StatusPill } from "../StatusPill/StatusPill";
import { TopologyBar } from "./TopologyBar";
import styles from "./IsoformsCard.module.css";

export function presentStates(topologies: string[]): string[] {
  const seen = new Set<string>();
  for (const t of topologies) {
    for (const ch of t) seen.add(ch);
  }
  return ["M", "O", "I", "S", "B"].filter((s) => seen.has(s));
}

/** Format a nullable percent as "x.x%" or an em-dash. */
export function fmtPct(v: number | null | undefined): string {
  return v == null ? "—" : `${v.toFixed(1)}%`;
}

/** Terminal-orientation pill — teal when the terminus faces the
 *  extracellular space, neutral when it sits cytoplasmic. */
export function orientationPill(o: Orientation) {
  return (
    <StatusPill tone={o === "extracellular" ? "teal" : "neutral"} size="sm">
      {prettyEnum(o)}
    </StatusPill>
  );
}

/**
 * The six DeepTMHMM topology-detail cells shared by the canonical and
 * alternative-isoform rows: ECD length · ICD length · TM-helix count ·
 * N-terminal orientation · C-terminal orientation · signal-peptide
 * length. Both `canonical_topology` (CanonicalTopology) and each
 * `isoform_topologies[]` entry (IsoformTopology) structurally carry
 * these fields, so the Pick below type-checks for either. Orthologs
 * only carry ECD length + TM count from Compara directly, so
 * `orthologRow` renders its own cells — deriving ICD length, the two
 * terminal orientations, and signal-peptide length from the ortholog's
 * DeepTMHMM topology string (see `deriveOrthologDetail`).
 */
export type TopologyDetail = Pick<
  IsoformTopology,
  | "ecd_length_residues"
  | "icd_length_residues"
  | "tm_helix_count"
  | "n_terminal_orientation"
  | "c_terminal_orientation"
  | "signal_peptide_length"
>;

export function topologyDetailCells(t: TopologyDetail) {
  return (
    <>
      <td>{t.signal_peptide_length} aa</td>
      <td>{t.ecd_length_residues} aa</td>
      <td>{t.icd_length_residues} aa</td>
      <td>{t.tm_helix_count}</td>
      <td>{orientationPill(t.n_terminal_orientation)}</td>
      <td>{orientationPill(t.c_terminal_orientation)}</td>
    </>
  );
}

/** Map a DeepTMHMM terminal-side character to the viewer's two-member
 *  Orientation union. O (outside) / B (beta-strand, periplasm-facing) →
 *  extracellular; I (inside) → cytoplasmic. Anything else (a membrane
 *  residue at the terminus, or an empty string) is "indeterminate" in
 *  the backend enum, which the viewer's Orientation type can't express —
 *  return null so the caller renders an em-dash for that one cell. */
function terminalOrientation(side: string): Orientation | null {
  if (side === "O" || side === "B") return "extracellular";
  if (side === "I") return "cytoplasmic";
  return null;
}

/**
 * Derive the topology-detail scalars Ensembl Compara doesn't store on an
 * `OrthologEntry` — signal-peptide length, ICD length, and the two
 * terminal orientations — straight from the per-residue DeepTMHMM
 * topology string the ortholog now carries. Mirrors the backend parse in
 * `sources/deeptmhmm.py` exactly: the leading run of "S" is the signal
 * peptide; ICD length is the count of "I" (cytoplasmic) residues; the
 * terminal orientation is the first / last non-"S" character.
 */
function deriveOrthologDetail(topology: string): {
  signal_peptide_length: number;
  icd_length_residues: number;
  n_terminal_orientation: Orientation | null;
  c_terminal_orientation: Orientation | null;
} {
  const topo = topology.toUpperCase();
  let sp = 0;
  for (const ch of topo) {
    if (ch === "S") sp += 1;
    else break;
  }
  let firstNonS = "";
  let lastNonS = "";
  let icd = 0;
  for (const ch of topo) {
    if (ch !== "S") {
      if (firstNonS === "") firstNonS = ch;
      lastNonS = ch;
    }
    if (ch === "I") icd += 1;
  }
  return {
    signal_peptide_length: sp,
    icd_length_residues: icd,
    n_terminal_orientation: terminalOrientation(firstNonS),
    c_terminal_orientation: terminalOrientation(lastNonS),
  };
}

/**
 * Paralog specificity-risk tier from a percent identity. Bands follow
 * HPA antigen-design practice (Edfors et al. 2018, PMID 30297845):
 *   > 80% → multitarget likely ("high", red)
 *   60–80% → caution           ("med",  orange)
 *   < 60% → lower risk         ("low",  green)
 */
export function paralogRiskTier(pct: number | null): "high" | "med" | "low" | null {
  if (pct == null) return null;
  if (pct > 80) return "high";
  if (pct >= 60) return "med";
  return "low";
}

/**
 * Ortholog species-relevance tier from an ECD percent identity.
 *   ≥ 85% → high relevance ("high", green)
 *   60–85% → intermediate  ("med",  orange)
 *   < 60% → higher-risk    ("low",  red)
 */
export function orthologRelevanceTier(pct: number | null): "high" | "med" | "low" | null {
  if (pct == null) return null;
  if (pct >= 85) return "high";
  if (pct >= 60) return "med";
  return "low";
}

/** Color class for an ortholog ECD %id cell. Note the inverted polarity
 *  vs paralogs: high relevance is GREEN (riskLow class), low relevance is
 *  RED (riskHigh class). */
export function orthologToneClass(pct: number | null | undefined): string {
  const tier = orthologRelevanceTier(pct ?? null);
  if (tier === "high") return styles.riskLow; // green
  if (tier === "med") return styles.riskMed; // orange
  if (tier === "low") return styles.riskHigh; // red
  return "";
}

/**
 * Tone class for a within-species paralog identity — same bands as
 * `orthologToneClass` but inverse polarity (higher identity = more
 * antibody cross-reactivity risk = red).
 */
export function paralogToneClass(pct: number | null | undefined): string {
  const tier = paralogRiskTier(pct ?? null);
  if (tier === "high") return styles.riskHigh; // red
  if (tier === "med") return styles.riskMed; // orange
  if (tier === "low") return styles.riskLow; // green
  return "";
}

/**
 * Render an identity/similarity % as a very-light, borderless,
 * pill-shaped badge tinted by `toneClass`. Null → a muted em-dash, no
 * pill. Shared by every identity column in the sequence-variants table
 * so isoforms, orthologs, and paralogs read consistently.
 */
export function similarityCell(pct: number | null | undefined, toneClass: string) {
  if (pct == null) return <span className={styles.muted}>{fmtPct(pct)}</span>;
  return (
    <span className={`${styles.valuePill}${toneClass ? ` ${toneClass}` : ""}`}>
      {fmtPct(pct)}
    </span>
  );
}

/**
 * The percent identity a paralog chip is colored + floored by: ECD
 * identity when the protein has an extracellular domain, else the
 * whole-protein (full-length) identity so ECD-less proteins (SRC-family
 * kinases, soluble / cytoplasmic enzymes) still get a homology-based
 * cross-reactivity tier rather than a neutral "no ECD" chip. Null only on
 * pre-population records that carry neither number.
 */
export function paralogRiskValue(p: ParalogEntry): number | null {
  return p.ecd_pct_identity ?? p.full_length_pct_identity ?? null;
}

/**
 * One ortholog row in the unified sequence-variants table. Rendered for
 * each mouse / cynomolgus entry.
 */
export function orthologRow(
  e: OrthologEntry,
  key: string,
  species: string,
  maxResidues: number,
) {
  const ecdMissing = e.ecd_pct_identity_to_human_canonical == null;
  const detail = e.per_residue_topology
    ? deriveOrthologDetail(e.per_residue_topology)
    : null;
  return (
    <tr key={key}>
      <td>
        <div className={styles.variantCell}>
          <StatusPill tone="lavender" size="sm">
            {species}
          </StatusPill>
          <a
            className={styles.link}
            href={`https://www.uniprot.org/uniprotkb/${e.ortholog_uniprot_acc}`}
            target="_blank"
            rel="noopener noreferrer"
          >
            <span className={styles.mono}>{e.ortholog_uniprot_acc}</span>
          </a>
          <span className={styles.variantSub}>
            {prettyEnum(e.type)}
            {e.is_canonical ? "" : " · alt isoform"}
          </span>
        </div>
      </td>
      <td>
        {similarityCell(
          e.full_length_pct_identity_to_human_canonical,
          orthologToneClass(e.full_length_pct_identity_to_human_canonical),
        )}
      </td>
      <td
        title={
          ecdMissing
            ? "Human protein has no ECD to compare (e.g. inner-leaflet, soluble, GPI-anchored)"
            : undefined
        }
      >
        {similarityCell(
          e.ecd_pct_identity_to_human_canonical,
          orthologToneClass(e.ecd_pct_identity_to_human_canonical),
        )}
      </td>
      <td className={detail ? undefined : styles.muted}>
        {detail ? `${detail.signal_peptide_length} aa` : "—"}
      </td>
      <td>{e.ecd_length_residues} aa</td>
      <td className={detail ? undefined : styles.muted}>
        {detail ? `${detail.icd_length_residues} aa` : "—"}
      </td>
      <td>{e.tm_helix_count}</td>
      <td className={detail?.n_terminal_orientation ? undefined : styles.muted}>
        {detail?.n_terminal_orientation
          ? orientationPill(detail.n_terminal_orientation)
          : "—"}
      </td>
      <td className={detail?.c_terminal_orientation ? undefined : styles.muted}>
        {detail?.c_terminal_orientation
          ? orientationPill(detail.c_terminal_orientation)
          : "—"}
      </td>
      <td className={styles.topoCell}>
        {e.per_residue_topology ? (
          <TopologyBar
            topology={e.per_residue_topology}
            ariaLabel={`${e.ortholog_symbol} ortholog topology`}
            maxResidues={maxResidues}
            canonicalFrame={e.per_residue_topology_canonical_frame}
          />
        ) : (
          <span className={styles.muted}>no topology</span>
        )}
      </td>
    </tr>
  );
}

/**
 * One close-paralog row (>=80% full-length identity) in the variants table.
 * Unlike orthologs, close paralogs carry their real DeepTMHMM scalar fields
 * directly (sourced from topology_public via the deep-dive assembly).
 */
export function paralogRow(p: ParalogEntry, key: string, maxResidues: number) {
  const ecdMissing = p.ecd_pct_identity == null;
  return (
    <tr key={key}>
      <td>
        <div className={styles.variantCell}>
          <StatusPill tone="danger" size="sm">
            Paralog
          </StatusPill>
          <a
            className={styles.link}
            href={`https://www.uniprot.org/uniprotkb/${p.paralog_uniprot_acc}`}
            target="_blank"
            rel="noopener noreferrer"
          >
            <span className={styles.mono}>{p.paralog_symbol}</span>
          </a>
          <span className={styles.variantSub}>within-species</span>
        </div>
      </td>
      <td>
        {similarityCell(
          p.full_length_pct_identity,
          paralogToneClass(p.full_length_pct_identity),
        )}
      </td>
      <td
        title={ecdMissing ? "No ECD to compare (no surface-exposed residues)" : undefined}
      >
        {similarityCell(p.ecd_pct_identity, paralogToneClass(p.ecd_pct_identity))}
      </td>
      <td className={styles.muted}>—</td>
      <td className={p.ecd_length_residues != null ? undefined : styles.muted}>
        {p.ecd_length_residues != null ? `${p.ecd_length_residues} aa` : "—"}
      </td>
      <td className={styles.muted}>—</td>
      <td>{p.tm_helix_count ?? "—"}</td>
      <td className={styles.muted}>—</td>
      <td className={styles.muted}>—</td>
      <td className={styles.topoCell}>
        {p.per_residue_topology ? (
          <TopologyBar
            topology={p.per_residue_topology}
            ariaLabel={`${p.paralog_symbol} paralog topology`}
            maxResidues={maxResidues}
            canonicalFrame={p.per_residue_topology_canonical_frame}
          />
        ) : (
          <span className={styles.muted}>no topology</span>
        )}
      </td>
    </tr>
  );
}
