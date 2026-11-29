"use client";

import type { ReactNode } from "react";
import { TYPICAL_ANTIBODY_INTERFACE_A2 } from "../../../lib/citations";
import { prettyEnum } from "../../../lib/enums";
import { ecSites } from "../../../lib/surface-bind";
import type { SurfaceomeRecord } from "../../../lib/surfaceome-types";
import { tooltips } from "../../../lib/tooltips";
import { ChipLabelValue } from "../ChipLabelValue/ChipLabelValue";
import { StatusPill } from "../StatusPill/StatusPill";
import styles from "./FiltersCard.module.css";
import {
  ecdAccessibilityTone,
  orthologPillLabel,
  paralogIdentityTone,
  parseUniprotFamily,
  positiveBoolPill,
  TT_HGNC_GROUP,
  TT_TM_COUNT,
  TT_UNIPROT_FAMILY,
  type FilterGroup,
} from "./filtersCardHelpers";

/**
 * Build the deterministic-provenance chip groups for the §01 FiltersCard:
 * Family & gene group, Topology, Paralogs, Cross-species, Candidate sites.
 */
export function buildDeterministicFilterGroups(rec: SurfaceomeRecord): {
  detGroups: FilterGroup[];
  hasUniprotFamily: boolean;
  hasHgncFamily: boolean;
} {
  const f = rec.filters;
  const es = rec.executive_summary;
  const topo = rec.deterministic_features.canonical_topology;
  const orthos = rec.deterministic_features.orthologs;
  const isoforms = rec.deterministic_features.isoform_topologies;

  const isoformTotal = 1 + isoforms.length;
  const distinctIsoCount = isoforms.filter(
    (iso) => iso.per_residue_topology !== topo.per_residue_topology,
  ).length;
  const mousePill = orthologPillLabel(f.mouse_ortholog_ecd_pct_identity, orthos.mouse);
  const cynoPill = orthologPillLabel(f.cyno_ortholog_ecd_pct_identity, orthos.cynomolgus);

  const uniprotFamilyPills: ReactNode[] = es.uniprot_family
    ? parseUniprotFamily(es.uniprot_family).map((seg, i) => (
        <StatusPill
          key={`uf-${i}`}
          tone="neutral"
          size="sm"
          title={TT_UNIPROT_FAMILY}
        >
          {seg.level} · <span className={styles.familyName}>{seg.name}</span>
        </StatusPill>
      ))
    : [];

  // Guard with `?? []` so records omitting hgnc_gene_groups still render.
  const hgncFamilyPills: ReactNode[] = (es.hgnc_gene_groups ?? []).map(
    (group, i) => (
      <StatusPill key={`hg-${i}`} tone="neutral" size="sm" title={TT_HGNC_GROUP}>
        <span className={styles.familyName}>{group}</span>
      </StatusPill>
    ),
  );

  const paralogPills = buildParalogPills(rec);
  const candidateSitePills = buildCandidateSitePills(rec);

  const detGroups: FilterGroup[] = [
    ...(uniprotFamilyPills.length > 0 || hgncFamilyPills.length > 0
      ? [
          {
            label: "Family & gene group",
            provenance: "deterministic" as const,
            pills: [...uniprotFamilyPills, ...hgncFamilyPills],
          },
        ]
      : []),
    {
      label: "Topology",
      provenance: "deterministic",
      pills: [
        <StatusPill key="tm" tone="neutral" size="sm" title={TT_TM_COUNT}>
          {topo.tm_helix_count} TM
        </StatusPill>,
        positiveBoolPill("N-term extracellular", f.n_term_extracellular),
        positiveBoolPill("C-term extracellular", f.c_term_extracellular),
        <StatusPill
          key="isoforms"
          tone={distinctIsoCount > 0 ? "amber" : "neutral"}
          size="sm"
          title={
            isoforms.length > 0
              ? "Total isoform topology models (canonical + alternates), " +
                "with the count of alternates whose per-residue topology " +
                "differs from canonical. >0 distinct = isoform-decoy risk: " +
                "an alternate exposes a different TM/SP arrangement and may " +
                "compete with the canonical surface form for binder " +
                "occupancy (the §Risks card details the strength)."
              : undefined
          }
        >
          {isoformTotal} isoform{isoformTotal === 1 ? "" : "s"}
          {isoforms.length > 0
            ? ` · ${distinctIsoCount} distinct topology`
            : ""}
        </StatusPill>,
        <StatusPill
          key="ecd"
          tone={ecdAccessibilityTone(f.ecd_accessibility_class)}
          size="sm"
          title={tooltips.catalog_ecd_class}
        >
          ECD · {prettyEnum(f.ecd_accessibility_class)}
        </StatusPill>,
      ],
    },
    {
      label: "Paralogs",
      provenance: "deterministic",
      pills: paralogPills,
    },
    {
      label: "Cross-species",
      provenance: "deterministic",
      pills: [
        <StatusPill
          key="m"
          tone={mousePill.tone}
          size="sm"
          title={
            mousePill.title ? (
              <>
                {tooltips.ortholog_species_relevance}
                <br />
                <br />
                {mousePill.title}
              </>
            ) : (
              tooltips.ortholog_species_relevance
            )
          }
        >
          <ChipLabelValue label="mouse" value={mousePill.text} />
        </StatusPill>,
        <StatusPill
          key="c"
          tone={cynoPill.tone}
          size="sm"
          title={
            cynoPill.title ? (
              <>
                {tooltips.ortholog_species_relevance}
                <br />
                <br />
                {cynoPill.title}
              </>
            ) : (
              tooltips.ortholog_species_relevance
            )
          }
        >
          <ChipLabelValue label="cyno" value={cynoPill.text} />
        </StatusPill>,
      ],
    },
    {
      label: "Candidate sites",
      provenance: "deterministic",
      pills: candidateSitePills,
    },
  ];

  return {
    detGroups,
    hasUniprotFamily: uniprotFamilyPills.length > 0,
    hasHgncFamily: hgncFamilyPills.length > 0,
  };
}

function buildParalogPills(rec: SurfaceomeRecord): ReactNode[] {
  const f = rec.filters;
  const paralogs = rec.deterministic_features.paralogs;
  if (paralogs.length === 0) {
    return [
      <StatusPill
        key="p-none"
        tone="success"
        size="sm"
        title={
          <>
            {tooltips.paralog_specificity}
            <br />
            <br />
            No paralogs in Compara — no within-family cross-reactivity risk.
          </>
        }
      >
        no Compara paralogs
      </StatusPill>,
    ];
  }
  const nMultitarget = paralogs.filter((p) => {
    const v = p.ecd_pct_identity ?? p.full_length_pct_identity;
    return v != null && v > 80;
  }).length;
  const nCaution = paralogs.filter((p) => {
    const v = p.ecd_pct_identity ?? p.full_length_pct_identity;
    return v != null && v >= 60 && v <= 80;
  }).length;
  const out: ReactNode[] = [];
  if (f.max_paralog_ecd_pct_identity != null) {
    out.push(
      <StatusPill
        key="p-max"
        tone={paralogIdentityTone(f.max_paralog_ecd_pct_identity)}
        size="sm"
        title={tooltips.paralog_specificity}
      >
        <ChipLabelValue
          label="max %ECD identity"
          value={`${f.max_paralog_ecd_pct_identity.toFixed(1)}%`}
        />
      </StatusPill>,
    );
  }
  out.push(
    <StatusPill
      key="p-multitarget"
      tone={nMultitarget > 0 ? "danger" : "success"}
      size="sm"
      title={tooltips.paralog_specificity}
    >
      {nMultitarget} multitarget likely
    </StatusPill>,
  );
  if (nCaution > 0) {
    out.push(
      <StatusPill
        key="p-caution"
        tone="amber"
        size="sm"
        title={tooltips.paralog_specificity}
      >
        {nCaution} caution
      </StatusPill>,
    );
  }
  return out;
}

function buildCandidateSitePills(rec: SurfaceomeRecord): ReactNode[] {
  const sb = rec.deterministic_features.surface_bind;
  const ec = ecSites(
    sb.sites,
    rec.deterministic_features.canonical_topology.per_residue_topology,
  );
  const ecCount = ec.length;
  const nAtTypical = ec.filter(
    (s) => s.area_a2 >= TYPICAL_ANTIBODY_INTERFACE_A2,
  ).length;
  if (!sb.has_data) {
    return [
      <StatusPill
        key="sb-not-in"
        tone="neutral"
        size="sm"
        title="Not in SURFACE-Bind's dataset — filtered at structural-quality screening, so targetability wasn't assessed."
      >
        not in SURFACE-Bind
      </StatusPill>,
    ];
  }
  if (sb.n_sites === 0) {
    return [
      <StatusPill
        key="sb-scored-empty"
        tone="danger"
        size="sm"
        title="Scored by SURFACE-Bind, but no surface patches cleared the MaSIF targetability threshold."
      >
        <ChipLabelValue label="scored" value="no patches" />
      </StatusPill>,
    ];
  }
  if (ecCount === 0) {
    return [
      <StatusPill
        key="sb-no-ec"
        tone="danger"
        size="sm"
        title={`Scored ${sb.n_sites} surface patch${
          sb.n_sites === 1 ? "" : "es"
        }, but every anchor sits on an intracellular / membrane face — none are extracellular, so none are reachable by a systemic antibody.`}
      >
        0 EC sites
      </StatusPill>,
    ];
  }
  return [
    <StatusPill
      key="sb-sites"
      tone="success"
      size="sm"
      title={`Extracellular surface patches SURFACE-Bind's MaSIF model scored as designable binder sites${
        ecCount < sb.n_sites
          ? ` (${sb.n_sites} scored in total; ${
              sb.n_sites - ecCount
            } anchor on intracellular / membrane faces and are excluded)`
          : ""
      }.`}
    >
      {ecCount} EC site{ecCount === 1 ? "" : "s"}
    </StatusPill>,
    <StatusPill
      key="sb-typical"
      tone={nAtTypical > 0 ? "success" : "amber"}
      size="sm"
      title="EC sites whose buried area reaches the typical antibody-antigen interface (≥1,103 Å², Ramaraj et al. 2012, PMID:22246133) — patches large enough to seat an antibody footprint."
    >
      {nAtTypical} ≥ typical interface
    </StatusPill>,
  ];
}
