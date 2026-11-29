"use client";

import type { ReactNode } from "react";
import { prettyEnum } from "../../../lib/enums";
import type {
  AccessibilityModulationObservation,
  SurfaceomeRecord,
} from "../../../lib/surfaceome-types";
import { tooltips } from "../../../lib/tooltips";
import { InfoTip } from "../../InfoTip/InfoTip";
import { ReasoningDrawer } from "../ReasoningDrawer/ReasoningDrawer";
import styles from "./GeneHeader.module.css";

function tierCounts(rec: SurfaceomeRecord) {
  let primary = 0;
  let secondary = 0;
  let tertiary = 0;
  // `rec.evidence` is lazy-loaded and may be undefined until merged in.
  const ledger = rec.evidence ?? [];
  for (const e of ledger) {
    if (e.evidence_tier === "primary") primary += 1;
    else if (e.evidence_tier === "secondary") secondary += 1;
    else if (e.evidence_tier === "tertiary") tertiary += 1;
  }
  return { primary, secondary, tertiary, total: ledger.length };
}

// All four vitals share one traffic-light scale: green (high / direct
// evidence) → yellow (moderate) → red (low / negative), plus gray for
// unknown / no-signal. See `.h-vital-display.tone-*` in globals.css.
export function accessibilityTone(value: string) {
  if (value === "high") return "success" as const;
  if (value === "moderate") return "amber" as const;
  if (value === "low") return "danger" as const;
  if (value === "no") return "danger" as const;
  return "neutral" as const;
}

function gradeTone(value: string) {
  if (value === "direct_multi_method") return "success" as const;
  if (value === "direct_single_method") return "success" as const;
  if (value === "supportive_but_indirect") return "amber" as const;
  if (value === "conflicting") return "amber" as const;
  return "neutral" as const;
}

function stateDependenceTone(value: string) {
  if (value === "low") return "danger" as const;
  if (value === "moderate") return "amber" as const;
  if (value === "high") return "success" as const;
  return "neutral" as const;
}

function confidenceTone(value: string) {
  if (value === "high") return "success" as const;
  if (value === "moderate") return "amber" as const;
  if (value === "low") return "danger" as const;
  return "neutral" as const;
}

/** Map a vital tone enum to the `.h-vital-display` tone modifier class. */
export function vitalToneClass(
  tone: "success" | "amber" | "danger" | "neutral",
): string {
  return `tone-${tone}`;
}

/** Structured body for the State-dependence "Reasoning" drawer. */
function stateModulationBody(
  observations: readonly AccessibilityModulationObservation[],
): ReactNode {
  return (
    <div className={styles.stateModList}>
      {observations.map((m, i) => {
        const category =
          m.category === "other" && m.category_other_label
            ? m.category_other_label
            : prettyEnum(m.category);
        const trigger = m.cell_state_trigger
          ? ` · ${prettyEnum(m.cell_state_trigger)}`
          : "";
        return (
          <div key={i} className={styles.stateModItem}>
            <p className={`label-mono ${styles.stateModCategory}`}>
              {category}
              {trigger}
            </p>
            <p className={styles.stateModChange}>{m.change}</p>
            <p className={styles.stateModImplication}>
              {m.accessibility_implication}
            </p>
          </div>
        );
      })}
    </div>
  );
}

/** At-a-glance 3-up vitals row: Experimental surface evidence,
 *  Confidence, and State dependence, each paired with its ReasoningDrawer. */
export function GeneHeaderVitals({ rec }: { rec: SurfaceomeRecord }) {
  const exec = rec.executive_summary;
  const counts = tierCounts(rec);
  const gradeT = gradeTone(exec.evidence_grade_summary);
  const confT = confidenceTone(exec.confidence);
  const stateT = stateDependenceTone(exec.state_dependence);

  return (
    <dl className={styles.vitals}>
      <div className={styles.vital}>
        <dt className={`label-mono ${styles.vitalK}`}>
          Experimental surface evidence
          <InfoTip>{tooltips.experimental_surface_evidence}</InfoTip>
        </dt>
        <dd className={styles.vitalV}>
          <p className={`h-vital-display ${vitalToneClass(gradeT)}`}>
            {prettyEnum(exec.evidence_grade_summary)}
          </p>
          <span className={styles.vitalSub}>
            {counts.total} entries
          </span>
          <ReasoningDrawer
            eyebrow={`Surface evidence · ${prettyEnum(
              exec.evidence_grade_summary,
            )}`}
            title="Why this grade?"
            ariaLabel={`Why this evidence grade is ${prettyEnum(
              exec.evidence_grade_summary,
            )}`}
            reasoning={rec.surface_evidence.grade_rationale ?? ""}
            citedEvidenceIds={Array.from(
              new Set(
                rec.surface_evidence.methods.flatMap(
                  (m) => m.cited_evidence_ids,
                ),
              ),
            )}
          />
        </dd>
      </div>

      <div className={styles.vital}>
        <dt className={`label-mono ${styles.vitalK}`}>
          Confidence
          <InfoTip>{tooltips.confidence}</InfoTip>
        </dt>
        <dd className={styles.vitalV}>
          <p className={`h-vital-display ${vitalToneClass(confT)}`}>
            {prettyEnum(exec.confidence)}
          </p>
          <span className={styles.vitalSub}>
            {counts.primary} primary · {counts.secondary} secondary
          </span>
          <ReasoningDrawer
            eyebrow={`Confidence · ${prettyEnum(exec.confidence)}`}
            title="Why this confidence?"
            ariaLabel={`Why this confidence is ${prettyEnum(
              exec.confidence,
            )}`}
            reasoning={rec.confidence_reasoning ?? ""}
            citedEvidenceIds={exec.cited_evidence_ids}
          />
        </dd>
      </div>

      <div className={styles.vital}>
        <dt className={`label-mono ${styles.vitalK}`}>
          State dependence
          <InfoTip>{tooltips.state_dependence}</InfoTip>
        </dt>
        <dd className={styles.vitalV}>
          <p className={`h-vital-display ${vitalToneClass(stateT)}`}>
            {prettyEnum(exec.state_dependence)}
          </p>
          {rec.biological_context.accessibility_modulation.length > 0 ? (
            <ReasoningDrawer
              eyebrow={`State dependence · ${prettyEnum(
                exec.state_dependence,
              )}`}
              title="What modulates surface access?"
              ariaLabel="How surface access changes with cell state"
              citedEvidenceIds={Array.from(
                new Set(
                  rec.biological_context.accessibility_modulation.flatMap(
                    (m) => m.cited_evidence_ids,
                  ),
                ),
              )}
            >
              {stateModulationBody(
                rec.biological_context.accessibility_modulation,
              )}
            </ReasoningDrawer>
          ) : null}
        </dd>
      </div>
    </dl>
  );
}
