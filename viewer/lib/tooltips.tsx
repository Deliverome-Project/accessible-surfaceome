import type { ReactNode } from "react";
import { catalogBiologyChipTooltips } from "./tooltips/catalog-chips-biology";
import { catalogEvidenceChipTooltips } from "./tooltips/catalog-chips-evidence";
import { catalogGroupTooltips } from "./tooltips/catalog-groups";
import { genePageTooltips } from "./tooltips/gene-page";

/**
 * Field-provenance tooltip text — one place to edit, shared across
 * cards. Reader-facing prose: avoids internal field names, internal
 * data-source names, and pipeline jargon. Two registers in use:
 *
 *   - **LLM-driven** lines — the deep-dive agent synthesizes from
 *     the evidence it retrieves via web search. The "**LLM-driven**"
 *     prefix is the reader's cue that the value isn't a structured
 *     dataset pull.
 *
 *   - Deterministic lines — pulled from a versioned scientific tool
 *     (DeepTMHMM, AlphaFold, SURFACE-Bind). No "LLM-driven" prefix.
 *
 * Keep prose under ~3 sentences per tooltip — the popover is small
 * and the reader is hovering, not reading a paper.
 */
export const tooltips: Record<string, ReactNode> = {
  ...genePageTooltips,
  ...catalogGroupTooltips,
  ...catalogBiologyChipTooltips,
  ...catalogEvidenceChipTooltips,
};
