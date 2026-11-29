"use client";

import { Fragment } from "react";
import { chipJumpTargets } from "../../../lib/chipJumpTargets";
import { prettyEnum } from "../../../lib/enums";
import type { SurfaceomeRecord } from "../../../lib/surfaceome-types";
import { InfoTip } from "../../InfoTip/InfoTip";
import { ChipJumpButton } from "../_shared/ChipJumpButton/ChipJumpButton";
import { ChipLabelValue } from "../ChipLabelValue/ChipLabelValue";
import {
  buildFeatureChips,
  FEATURE_TAB_LABEL,
  renderChipWithJump,
} from "../FeatureChips/FeatureChips";
import { SectionCard } from "../SectionCard/SectionCard";
import { StatusPill } from "../StatusPill/StatusPill";
import styles from "./FiltersCard.module.css";
import { buildDeterministicFilterGroups } from "./filtersCardDeterministicGroups";
import {
  buildGroupMeta,
  contradictionTone,
  type FilterGroup,
} from "./filtersCardHelpers";

interface Props {
  rec: SurfaceomeRecord;
  n: number;
}

const CONTRA_RANK: Record<string, number> = {
  unclear: 0,
  low: 1,
  moderate: 2,
  high: 3,
};

export function FiltersCard({ rec, n }: Props) {
  const es = rec.executive_summary;

  // Distinct accessibility-modulation categories present (drop "none",
  // "unknown", and any category matching headline surface_call_reason).
  const modCategories = Array.from(
    new Set(
      rec.biological_context.accessibility_modulation
        .map((m) => m.category)
        .filter(
          (c) =>
            c &&
            c !== "none" &&
            c !== "unknown" &&
            c !== es.surface_call_reason,
        ),
    ),
  );

  // Highest-severity contradicting-evidence signal echoed from §02.
  const contradictions = rec.surface_evidence.contradicting_evidence;
  const maxContradictionSeverity =
    contradictions.length === 0
      ? "none"
      : contradictions.reduce(
          (best, c) =>
            (CONTRA_RANK[c.severity_for_surface_accessibility] ?? 0) >
            (CONTRA_RANK[best] ?? 0)
              ? c.severity_for_surface_accessibility
              : best,
          contradictions[0].severity_for_surface_accessibility as string,
        );

  const primaryCompartmentLabel = prettyEnum(
    rec.biological_context.subcellular_localization.primary_compartment,
  );

  const contradictionInfoTip = (
    <InfoTip label="About the contradiction chip">
      {"Highest severity of contradicting evidence against the surface " +
        "call (from §02 Surface evidence → Contradicting evidence). " +
        "none = no contradictions in the ledger; low / moderate / high = " +
        "the strongest contradiction's impact on the surface-accessibility " +
        "call; unclear = logged but impact not gradable."}
    </InfoTip>
  );

  const contradictionPill = (
    <StatusPill
      tone={contradictionTone(maxContradictionSeverity)}
      size="sm"
    >
      <ChipLabelValue
        label="contradiction"
        value={
          maxContradictionSeverity === "none"
            ? "none"
            : prettyEnum(maxContradictionSeverity)
        }
      />
    </StatusPill>
  );

  const llmGroups: FilterGroup[] = [
    {
      label: FEATURE_TAB_LABEL.biology,
      provenance: "llm",
      linkTo: "#section-biology",
      pills: [
        <StatusPill key="reason" tone="lavender" size="sm">
          <ChipLabelValue
            label="reason"
            value={prettyEnum(es.surface_call_reason)}
          />
        </StatusPill>,
        ...buildFeatureChips("biology", rec).map((m) =>
          renderChipWithJump(m, "biology"),
        ),
      ],
    },
    {
      label: "Accessibility context",
      provenance: "llm",
      linkTo: "#section-biology",
      pills: [
        <ChipJumpButton
          key="primary"
          targetId={chipJumpTargets.primaryCompartment}
          tabId="biology"
          ariaLabel={`Jump to Subcellular localization (primary: ${primaryCompartmentLabel})`}
        >
          <StatusPill tone="teal" size="sm">
            <ChipLabelValue
              label="primary"
              value={primaryCompartmentLabel}
            />
          </StatusPill>
        </ChipJumpButton>,
        maxContradictionSeverity === "none" ? (
          <Fragment key="contradiction">
            {contradictionPill}
            {contradictionInfoTip}
          </Fragment>
        ) : (
          <Fragment key="contradiction">
            <ChipJumpButton
              targetId={chipJumpTargets.contradictingEvidence}
              tabId="evidence"
              ariaLabel={`Jump to Contradicting evidence (${prettyEnum(
                maxContradictionSeverity,
              )})`}
            >
              {contradictionPill}
            </ChipJumpButton>
            {contradictionInfoTip}
          </Fragment>
        ),
        ...modCategories.map((c) => (
          <ChipJumpButton
            key={`mod-${c}`}
            targetId={chipJumpTargets.modulationCategory(c)}
            tabId="biology"
            ariaLabel={`Jump to Accessibility modulation: ${prettyEnum(c)}`}
          >
            <StatusPill tone="lavender" size="sm">
              {prettyEnum(c)}
            </StatusPill>
          </ChipJumpButton>
        )),
      ],
    },
    ...(["expression", "risks"] as const).map((cat) => ({
      label: FEATURE_TAB_LABEL[cat],
      provenance: "llm" as const,
      linkTo: `#section-${cat}`,
      pills: buildFeatureChips(cat, rec).map((m) => renderChipWithJump(m, cat)),
    })),
  ];

  const { detGroups, hasUniprotFamily, hasHgncFamily } =
    buildDeterministicFilterGroups(rec);
  const groupMeta = buildGroupMeta(rec, hasUniprotFamily, hasHgncFamily);

  const renderGroup = (g: FilterGroup) => {
    const meta = groupMeta[g.label];
    return (
      <div key={g.label} className={styles.group}>
        {/* Group heading is a <div>, not a <p>: some InfoTip bodies
         *  contain block content (e.g. the Expression group's <ul>). */}
        <div className={`label-mono ${styles.groupLabel}`}>
          {g.linkTo ? (
            <a href={g.linkTo} className={styles.groupLabelLink}>
              {g.label}
            </a>
          ) : (
            <span>{g.label}</span>
          )}
          {meta?.title ? (
            <InfoTip wide label={`About ${g.label}`}>
              {meta.title}
            </InfoTip>
          ) : null}
        </div>
        {meta?.links && meta.links.length > 0 ? (
          <p className={styles.groupLinks}>
            {meta.links.map((l) => (
              <a
                key={l.href}
                href={l.href}
                target="_blank"
                rel="noopener noreferrer"
                className={styles.groupLink}
                title={`Open ${l.label} in a new tab`}
              >
                {l.label} ↗
              </a>
            ))}
          </p>
        ) : null}
        <ul className={styles.pills}>
          {g.pills
            .filter((p) => p != null)
            .map((p, i) => (
              <li key={i}>{p}</li>
            ))}
        </ul>
      </div>
    );
  };

  return (
    <SectionCard
      n={n}
      eyebrow="Summary metrics"
      title="At-a-glance signal panel"
      meta="Fields available for catalog-level filtering · rolled up per gene"
    >
      {llmGroups.length > 0 ? (
        <>
          <p className={`label-mono ${styles.provenanceHeading}`}>LLM-driven</p>
          <div className={`${styles.groups} ${styles.groupsStacked}`}>
            {llmGroups.map(renderGroup)}
          </div>
        </>
      ) : null}

      <p className={`label-mono ${styles.provenanceHeading}`}>Deterministic</p>
      <div className={`${styles.groups} ${styles.groupsStacked}`}>
        {detGroups.map(renderGroup)}
      </div>
    </SectionCard>
  );
}
