/**
 * Quantitative refold QC metric parsing, plain-English decision and rung
 * explanations, and nearest-contact distance calculations for L1 sites.
 */
import type { L1GeneContext } from "./api";
import type { L1Contact, L1Member } from "./types";

export interface L1RefoldMetric {
  label: string;
  value: string;
  tone: "pass" | "warn" | "neutral";
  help: string;
}

export type L1RefoldFlagKind = "flexible_tag_note" | "fold_shift" | null;

export interface L1RefoldFlagSummary {
  kind: L1RefoldFlagKind;
  summary: string | null;
}

/**
 * Parse quantitative refold QC metrics (`TM to native`, `site lDDT`, `native-region lDDT`,
 * `SpyTag003 RSA`, `ALFA RSA`) out of `model.note` and/or `site.status_detail` so they can
 * be shown as structured metric pills rather than buried in a muted caption.
 */
export function parseRefoldMetrics(
  ...sources: (string | null | undefined)[]
): L1RefoldMetric[] {
  const joined = sources.filter(Boolean).join("; ");
  if (!joined) return [];
  const out: L1RefoldMetric[] = [];
  const seen = new Set<string>();
  const add = (key: string, m: L1RefoldMetric) => {
    if (!seen.has(key)) {
      seen.add(key);
      out.push(m);
    }
  };

  const isRes1Nterm = /\brung\s+(?:multipass|type3)\b/i.test(joined);
  const coreLddt = /(?:folded-core lDDT|native-region lDDT)\s+([0-9.]+)/i.exec(joined);
  const tm = /(?:folded-core TM|TM to native)\s+([0-9.]+)/i.exec(joined);
  const coreOk = coreLddt ? Number(coreLddt[1]) >= 0.85 : tm ? Number(tm[1]) >= 0.8 : true;

  const alfa = /ALFA\s+(?:buried\s*\()?RSA\s+([0-9.]+)/i.exec(joined);
  const alfaBuried = alfa ? /ALFA\s+buried/i.test(joined) || Number(alfa[1]) < 0.25 : /ALFA\s+buried/i.test(joined);
  const alfaOk = !alfaBuried;

  if (coreLddt) {
    const v = Number(coreLddt[1]);
    const ok = v >= 0.85;
    add("core", {
      label: ok ? "Core fold intact" : "Core fold shifted",
      value: `(${v.toFixed(2)})`,
      tone: ok ? "pass" : "warn",
      help: "Folded-core lDDT across confident native residues (pLDDT ≥ 70), excluding disordered tails. ≥ 0.85 passes.",
    });
  } else if (tm) {
    const v = Number(tm[1]);
    const ok = v >= 0.8;
    add("core", {
      label: ok ? "Core fold intact" : "Core fold shifted",
      value: `(TM ${v.toFixed(2)})`,
      tone: ok ? "pass" : "warn",
      help: "TM-score comparing the tagged refold to the native structure (≥ 0.80 = fold preserved).",
    });
  }
  const siteLddt = /(?:site lDDT|lDDT within 15 of the site)\s+([0-9.]+)/i.exec(joined);
  if (siteLddt) {
    const v = Number(siteLddt[1]);
    const ok = v >= 0.7;
    if (!ok && isRes1Nterm && coreOk) {
      add("site", {
        label: "N-tail flexible",
        value: `(lDDT ${v.toFixed(2)})`,
        tone: "neutral",
        help: "First ~15 N-terminal residues are intrinsically flexible/disordered, so local lDDT reflects tail flexibility rather than core fold disruption.",
      });
    } else {
      add("site", {
        label: ok ? "Local site intact" : "Local site shifted",
        value: `(${v.toFixed(2)})`,
        tone: ok ? "pass" : "warn",
        help: "Site lDDT within ±15 residues of the tag insertion. ≥ 0.70 passes.",
      });
    }
  }
  const spy = /SpyTag003\s+(?:buried\s*\()?RSA\s+([0-9.]+)/i.exec(joined);
  if (spy) {
    const v = Number(spy[1]);
    const buried = /SpyTag003\s+buried/i.test(joined) || v < 0.25;
    const flexibleTuck = buried && coreOk && alfaOk;
    add("spy", {
      label: flexibleTuck ? "SpyTag tucked" : buried ? "SpyTag buried" : "SpyTag exposed",
      value: `(${Math.round(v * 100)}%)`,
      tone: flexibleTuck ? "neutral" : buried ? "warn" : "pass",
      help: flexibleTuck
        ? "In this static ColabFold snapshot, the flexible SpyTag003 peptide packs onto the native surface or ligand cleft while the core fold stays intact and ALFA remains exposed."
        : "SpyTag003 relative solvent accessibility in the tagged refold. ≥ 25% passes; < 25% flags as buried.",
    });
  }
  if (alfa) {
    const v = Number(alfa[1]);
    add("alfa", {
      label: alfaBuried ? "ALFA buried" : "ALFA exposed",
      value: `(${Math.round(v * 100)}%)`,
      tone: alfaBuried ? "warn" : "pass",
      help: "ALFA tag relative solvent accessibility in the tagged refold. ≥ 25% passes; < 25% flags as buried.",
    });
  }
  return out;
}

/**
 * Classify a tagged ColabFold refold `fail` verdict into either a benign static-snapshot
 * flexible-tag artifact (core fold intact and ALFA exposed) or a genuine core/local fold
 * shift, returning a concise plain-English summary (never raw semicolon-delimited notes).
 */
export function classifyRefoldFlag(
  model: { kind?: string; refold_verdict?: string | null; note?: string | null } | null | undefined,
  site?: { rung?: string | null; status_detail?: string | null } | null,
): L1RefoldFlagSummary {
  if (!model || model.kind !== "tagged" || model.refold_verdict !== "fail") {
    return { kind: null, summary: null };
  }
  const joined = [model.note, site?.status_detail].filter(Boolean).join("; ");
  const coreM = /(?:folded-core lDDT|native-region lDDT)\s+([0-9.]+)/i.exec(joined);
  const coreVal = coreM ? Number(coreM[1]) : null;
  const coreFail = (coreVal != null && coreVal < 0.85) || /native-region lDDT\s+[0-9.]+\s*<\s*0\.85/i.test(joined);

  const alfaM = /ALFA\s+(?:buried\s*\()?RSA\s+([0-9.]+)/i.exec(joined);
  const alfaVal = alfaM ? Number(alfaM[1]) : null;
  const alfaFail = /ALFA\s+buried/i.test(joined) || (alfaVal != null && alfaVal < 0.25);

  const isRes1Nterm =
    /\brung\s+(?:multipass|type3)\b/i.test(joined) || (site?.rung != null && /^n at residue 1/i.test(site.rung));
  const siteM = /(?:site lDDT|lDDT within 15 of the site)\s+([0-9.]+)/i.exec(joined);
  const siteVal = siteM ? Number(siteM[1]) : null;
  const siteFail = (siteVal != null && siteVal < 0.7) || /lDDT within 15 of the site\s+[0-9.]+\s*<\s*0\.7/i.test(joined);

  if (!coreFail && !alfaFail && (!siteFail || isRes1Nterm)) {
    const spyM = /SpyTag003\s+(?:buried\s*\()?RSA\s+([0-9.]+)/i.exec(joined);
    const spyBuried = /SpyTag003\s+buried/i.test(joined) || (spyM != null && Number(spyM[1]) < 0.25);
    if (spyBuried) {
      return {
        kind: "flexible_tag_note",
        summary:
          "Native core fold is intact and ALFA remains exposed; in this static ColabFold snapshot the flexible SpyTag003 peptide tucks against the native surface or empty ligand cleft (typical for flexible peptide tags on GPCRs and ectodomains).",
      };
    }
    if (/epitope residues confidently packed/i.test(joined)) {
      return {
        kind: "flexible_tag_note",
        summary:
          "Native core fold is intact and both epitopes remain solvent-accessible; ColabFold packed a few flexible tag residues loosely against the native surface in this static snapshot.",
      };
    }
    if (/helix inside the cassette/i.test(joined)) {
      return {
        kind: "flexible_tag_note",
        summary:
          "Native core fold is intact and both epitopes remain exposed; ColabFold modeled a short transient helix inside the flexible tag cassette.",
      };
    }
    if (isRes1Nterm && siteFail) {
      return {
        kind: "flexible_tag_note",
        summary:
          "Native core fold is intact and both epitopes remain exposed; low local lDDT reflects the intrinsically flexible N-terminal tail rather than core fold disruption.",
      };
    }
    return {
      kind: "flexible_tag_note",
      summary:
        "Native core fold is intact and ALFA remains exposed; this flag reflects static ColabFold placement of the flexible tag cassette.",
    };
  }

  const reasons: string[] = [];
  if (coreFail) {
    reasons.push(coreVal != null ? `native core fold shifted (lDDT ${coreVal.toFixed(2)} < 0.85)` : "native core fold shifted");
  }
  if (siteFail && !isRes1Nterm) {
    reasons.push(siteVal != null ? `local site shifted (site lDDT ${siteVal.toFixed(2)} < 0.70)` : "local site shifted");
  }
  if (alfaFail) {
    reasons.push(alfaVal != null ? `ALFA epitope buried (RSA ${Math.round(alfaVal * 100)}%)` : "ALFA epitope buried");
  }
  const summary = reasons.length ? `${reasons[0][0].toUpperCase()}${reasons[0].slice(1)}${reasons.length > 1 ? `; ${reasons.slice(1).join("; ")}` : ""}` : "Automated refold thresholds were not met";
  return { kind: "fold_shift", summary };
}

const DECISION_LABELS: Record<string, string> = {
  internal_loop: "Internal extracellular loop",
  igk_swap: "Igκ leader replaces native signal peptide",
  igk_res1: "Igκ leader + tag at N-terminus",
  igk_tag: "Igκ leader + tag at N-terminus",
  native_site: "Tag after native signal-peptide cleavage",
  tag_alone: "N-terminal tag without Igκ leader",
  hold_no_passing_arm: "Retained after manual review (no arm passed automated refold thresholds)",
  ranked_proposal: "Runner-up candidate (ranker)",
  "ranked proposal": "Runner-up candidate (ranker)",
  snorkel: "C-terminal snorkel TM-module tag",
};

/** Translate raw internal `decision` tokens into plain-English labels for external scientists. */
export function explainDecision(decision: string | null | undefined): string | null {
  if (!decision) return null;
  const key = decision.trim();
  return DECISION_LABELS[key] ?? key;
}

/**
 * Plain-English explanation of WHY this member uses its assigned tagging strategy
 * (e.g., why neither N- nor C-terminus was free on dual-anchor/intracellular-termini proteins like BST2).
 */
export function explainRungContext(
  member: Pick<L1Member, "rung" | "sites">,
  topology: string | null | undefined,
  geneContext: L1GeneContext | null | undefined,
): string | null {
  const rung = member.rung.toLowerCase();
  const primary = member.sites.find((s) => s.is_primary !== false);
  const first = topology?.[0] ?? null;
  const last = topology && topology.length > 0 ? topology[topology.length - 1] : null;
  const gpiMention = !!(geneContext?.summary && /\bgpi\b/i.test(geneContext.summary));

  if (rung === "internal" || rung.includes("internal")) {
    const reasons: string[] = [];
    if (first === "I") reasons.push("N-terminus is intracellular");
    else if (first === "M") reasons.push("N-terminus starts in a TM helix");
    if (gpiMention) reasons.push("C-terminus is GPI-anchored");
    else if (last === "I") reasons.push("C-terminus is intracellular");
    else if (last === "M") reasons.push("C-terminus ends in a TM helix");
    let base =
      reasons.length === 2
        ? `Tagged in an internal extracellular loop because neither terminus is free for extracellular tagging (${reasons.join("; ")}).`
        : reasons.length === 1
          ? `Tagged in an internal extracellular loop (${reasons[0]}).`
          : "Tagged in an exposed internal extracellular loop selected to avoid binding sites and preserve native folding.";

    const hasSnorkel = member.sites.some(
      (s) =>
        s.is_primary !== false &&
        (/snorkel/i.test(s.decision ?? "") || /snorkel/i.test(s.cassette ?? "")),
    );
    if (!hasSnorkel && !gpiMention && last === "I" && topology) {
      const lastTm = topology.lastIndexOf("M");
      if (lastTm >= 0) {
        const cTailAa = topology.length - 1 - lastTm;
        if (cTailAa > 60) {
          base += ` No C-terminal snorkel backup: the cytoplasmic C-tail extends ${cTailAa} aa past the last TM helix (too far from the membrane to tether a snorkel TM).`;
        } else {
          const loopPct = primary?.rationale?.best_region_pct_of_published_regions;
          if (typeof loopPct === "number" && loopPct >= 0.25) {
            base += " No C-terminal snorkel backup needed because the top loop clears our published-loop threshold.";
          }
        }
      }
    }
    return base;
  }
  if (rung.startsWith("n after sp")) {
    if (primary?.leader?.toLowerCase().startsWith("igk")) {
      return "Extracellular N-terminus with a native signal peptide; swapped for the Igκ leader so the N-terminal tag cleaves cleanly and stays exposed.";
    }
    return "Extracellular N-terminus with a native signal peptide; tag placed immediately after the native SP cleavage site.";
  }
  if (rung.startsWith("n at residue 1")) {
    if (primary?.leader?.toLowerCase().startsWith("igk")) {
      return "Extracellular N-terminus without a native signal peptide; Igκ leader added ahead of residue 1 to direct surface translocation of the tag.";
    }
    return "Extracellular N-terminus without a native signal peptide; tag placed directly at residue 1.";
  }
  if (rung.includes("c-term")) {
    if (primary?.cassette?.toLowerCase().includes("snorkel")) {
      return "Intracellular C-terminus; uses a C-terminal snorkel TM module to project the SpyTag003 + ALFA tag into the extracellular space.";
    }
    return "Extracellular C-terminus; tag placed at the free C-terminal end without disrupting internal loops.";
  }
  return null;
}

export interface L1NearestContact {
  distanceAa: number;
  residue: number;
  label: string;
}

/**
 * Sequence distance (in aa) from a tag insertion residue to the nearest annotated
 * contact residue (curated PDB/DB, UniProt binding, or visible literature contacts).
 */
export function nearestContactInfo(
  insertAfter: number | null | undefined,
  contacts: readonly L1Contact[],
  curatedPositions: ReadonlySet<number>,
): L1NearestContact | null {
  if (insertAfter == null) return null;
  let best: L1NearestContact | null = null;
  for (const pos of curatedPositions) {
    const dist = Math.abs(pos - insertAfter);
    if (!best || dist < best.distanceAa) {
      best = { distanceAa: dist, residue: pos, label: `curated contact (${pos})` };
    }
  }
  for (const c of contacts) {
    if (c.confidence_tier === "hidden") continue;
    const dist = Math.abs(c.residue - insertAfter);
    if (!best || dist < best.distanceAa) {
      const src = c.source === "uniprot_binding" ? "UniProt binding" : "literature contact";
      best = { distanceAa: dist, residue: c.residue, label: `${src} (${c.aa ?? ""}${c.residue})` };
    }
  }
  return best;
}
