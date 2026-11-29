"use client";

import type { ReactNode } from "react";
import {
  CELL_GROUP_LABEL,
  CELL_GROUP_ORDER,
  METHOD_CLASS_LABEL,
  STATUS_HELP,
  STATUS_LABEL,
  STATUS_ORDER,
  armStatusLabel,
  letter,
  shortCitation,
  type ArmStatus,
  type CellGroup,
  type MethodClass,
  type StudyArm,
  type StudyIndex,
} from "../../lib/surface-proteomics";
import { InfoTip } from "../InfoTip/InfoTip";
import { tooltips } from "../../lib/tooltips";
import { statusTone } from "../surfaceome/ExpressionCard/StudyPresence";
import { SortableHeader } from "../surfaceome/_shared/SortableHeader";
import { SortResetButton } from "../surfaceome/_shared/SortResetButton";
import type { SortDir } from "../surfaceome/_shared/useTableSort";
import { StatusPill } from "../surfaceome/StatusPill/StatusPill";
import { FamilyChip } from "./FamilyChip";
import { ArmSources, Bar, ChipGroup, OverlapBar, PaperLinks } from "./StudyBadges";
import type { PaperGroup, StudyItem, StudySort } from "./types";
import styles from "./StudiesExplorer.module.css";

interface StudyTableProps {
  index: StudyIndex;
  arms: StudyArm[];
  selected: number[];
  counts: (arm: StudyArm) => boolean;
  pickOpen: boolean;
  setPickOpen: (open: boolean) => void;
  query: string;
  setQuery: (q: string) => void;
  statuses: Set<ArmStatus>;
  setStatuses: (v: Set<ArmStatus>) => void;
  cellGroups: Set<CellGroup>;
  setCellGroups: (v: Set<CellGroup>) => void;
  classes: Set<MethodClass>;
  setClasses: (v: Set<MethodClass>) => void;
  families: Set<string>;
  setFamilies: (v: Set<string>) => void;
  classOrder: MethodClass[];
  familyOrder: readonly string[];
  familyLabel: Map<string, string>;
  det: string | null;
  setDet: (v: string | null) => void;
  detHits: { set: Set<number>; symbol: string } | null;
  rowsCount: number;
  groups: PaperGroup[];
  autoOpen: boolean;
  expanded: Set<string>;
  toggleExpanded: (pub: string) => void;
  maxN: number;
  toggle: (i: number) => void;
  updateSelected: (next: number[]) => void;
  sortKey: StudySort | null;
  sortDir: SortDir;
  onSort: (k: StudySort) => void;
  resetSort: () => void;
  ariaSort: (k: StudySort) => "ascending" | "descending" | "none";
}

export function StudyTable({
  index,
  arms,
  selected,
  counts,
  pickOpen,
  setPickOpen,
  query,
  setQuery,
  statuses,
  setStatuses,
  cellGroups,
  setCellGroups,
  classes,
  setClasses,
  families,
  setFamilies,
  classOrder,
  familyOrder,
  familyLabel,
  det,
  setDet,
  detHits,
  rowsCount,
  groups,
  autoOpen,
  expanded,
  toggleExpanded,
  maxN,
  toggle,
  updateSelected,
  sortKey,
  sortDir,
  onSort,
  resetSort,
  ariaSort,
}: StudyTableProps) {
  const letterOf = new Map(selected.map((i, k) => [i, letter(k)]));
  const nPapersShown = groups.length;

  const armRow = ({ arm, i }: StudyItem, nested: boolean) => {
    const sel = selected.includes(i);
    const counted = counts(arm);
    return (
      <tr
        key={arm.id}
        id={`arm-${arm.id}`}
        className={`${sel ? styles.selectedRow : ""} ${counted ? "" : styles.notCounted} ${nested ? styles.armRow : ""}`}
      >
        <td>
          <label className={styles.pick}>
            <input
              type="checkbox"
              checked={sel}
              onChange={() => toggle(i)}
              aria-label={`Select ${arm.name}`}
            />
            {sel ? <span className={styles.letter}>{letterOf.get(i)}</span> : null}
          </label>
        </td>
        <td className={styles.studyCell}>
          <button type="button" className={styles.studyButton} onClick={() => toggle(i)}>
            {nested ? arm.name : shortCitation(arm)}
          </button>
          {nested ? null : <div className={styles.sub}>{arm.name}</div>}
          {nested ? null : <PaperLinks arm={arm} />}
          <ArmSources arm={arm} studyList={index.study_list} />
        </td>
        <td>{arm.year ?? "—"}</td>
        <td>
          <span className={styles.method}>
            <span className={`${styles.swatch} ${styles[`sw_${arm.method_class}`]}`} aria-hidden="true" />
            {METHOD_CLASS_LABEL[arm.method_class]}
          </span>
        </td>
        <td className={styles.chemCell}>
          <FamilyChip arm={arm} />
        </td>
        <td className={styles.sample}>
          {arm.sample}
          {arm.cell_group ? (
            <div className={styles.sub}>{CELL_GROUP_LABEL[arm.cell_group]}</div>
          ) : null}
        </td>
        <td className={styles.countCell}>
          {/* Bar inline with the number, like Surface overlap, so the
              two bars sit on the same line in every row — and, like it,
              left-aligned, so the header sits over the start of the bar
              instead of floating in the middle of the bar-plus-number pair. */}
          <span className={styles.countInline}>
            <Bar value={arm.n_proteins / maxN} inline />
            <span className={styles.countInlineNum}>{arm.n_proteins.toLocaleString("en-US")}</span>
          </span>
        </td>
        <td>
          <OverlapBar arm={arm} />
        </td>
        <td>
          <StatusPill size="sm" tone={statusTone(arm.status)} title={STATUS_HELP[arm.status]}>
            {armStatusLabel(arm, "pill")}
          </StatusPill>
          <div className={counted ? styles.countedYes : styles.countedNo}>
            {counted ? "counted" : "not counted"}
          </div>
          {arm.status_reason ? (
            <div className={styles.statusReason}>{arm.status_reason}</div>
          ) : null}
        </td>
      </tr>
    );
  };

  const paperRows = (g: PaperGroup) => {
    if (g.items.length === 1) return [armRow(g.items[0], false)];
    const all = arms.filter((a) => a.publication === g.pub);
    const first = g.items[0].arm;
    const open = autoOpen || expanded.has(g.pub);
    const nCounted = all.filter(counts).length;
    const anySelected = g.items.some(({ i }) => selected.includes(i));
    // Select or clear all of a paper's datasets at once (Kim et al. 2017's four, say).
    const paperIdx = arms.flatMap((a, i) => (a.publication === g.pub ? [i] : []));
    const allSelected = paperIdx.every((i) => selected.includes(i));
    const togglePaper = () => {
      if (allSelected) {
        updateSelected(selected.filter((i) => !paperIdx.includes(i)));
      } else {
        updateSelected([...selected, ...paperIdx.filter((i) => !selected.includes(i))]);
        if (!expanded.has(g.pub)) toggleExpanded(g.pub);
      }
    };
    const head = (
      <tr
        key={`paper-${g.pub}`}
        className={`${styles.paperRow} ${anySelected ? styles.selectedRow : ""} ${nCounted ? "" : styles.notCounted}`}
      >
        <td className={styles.paperPick}>
          <input
            type="checkbox"
            checked={allSelected}
            ref={(el) => {
              if (el) el.indeterminate = anySelected && !allSelected;
            }}
            onChange={togglePaper}
            aria-label={`Select all ${all.length} datasets of ${shortCitation(first)}`}
            title={`Select all ${all.length} datasets of this paper`}
          />
          <button
            type="button"
            className={styles.expandButton}
            aria-expanded={open}
            aria-label={`${open ? "Hide" : "Show"} the ${all.length} datasets of ${shortCitation(first)}`}
            onClick={() => toggleExpanded(g.pub)}
          >
            {open ? "▾" : "▸"}
          </button>
        </td>
        <td className={styles.studyCell}>
          <button type="button" className={styles.studyButton} onClick={() => toggleExpanded(g.pub)}>
            {shortCitation(first)}
          </button>
          {first.title ? <div className={styles.sub}>{first.title}</div> : null}
          <PaperLinks arm={first} />
        </td>
        <td>{first.year ?? "—"}</td>
        <td colSpan={6} className={styles.paperSummary}>
          {all.length} datasets: {nCounted} counted
          {all.length - nCounted ? `, ${all.length - nCounted} not counted` : ""}
          {g.items.length < all.length ? ` · ${g.items.length} match the filters` : ""}
          {!open ? (
            <button type="button" className={styles.linkButton} onClick={() => toggleExpanded(g.pub)}>
              show datasets
            </button>
          ) : null}
        </td>
      </tr>
    );
    return open ? [head, ...g.items.map((it) => armRow(it, true))] : [head];
  };

  const header = (k: StudySort, label: string, num = false, info?: ReactNode) => (
    <th aria-sort={ariaSort(k)} className={num ? styles.num : undefined}>
      <span className={styles.headWithTip}>
        <SortableHeader k={k} active={sortKey === k} direction={sortDir} onSort={onSort}>
          {label}
        </SortableHeader>
        {info ? (
          <InfoTip wide align="end" label={`About ${label}`}>
            {info}
          </InfoTip>
        ) : null}
      </span>
    </th>
  );

  return (
    <details
      className={styles.pickBox}
      open={pickOpen}
      onToggle={(e) => setPickOpen((e.currentTarget as HTMLDetailsElement).open)}
    >
      <summary className={styles.pickSummary}>
        <span className={`h-section ${styles.sectionTitle}`}>Choose datasets</span>
        <span className={styles.pickMeta}>
          {selected.length
            ? `${selected.length} selected · click to ${pickOpen ? "hide" : "change"} the list`
            : `${arms.length} datasets from ${index.n_publications} papers · click to ${pickOpen ? "hide" : "show"}`}
        </span>
      </summary>
      <p className={styles.sub}>
        A paper can contribute several datasets, for example one per cell line or labeling
        method. Faded rows are listed for completeness but not counted as surface evidence.
      </p>
      <div className={styles.controls}>
        <input
          id="dataset-search"
          type="search"
          className={styles.search}
          placeholder="Search author, cell type, method, PMID…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          aria-label="Search datasets"
        />
        <ChipGroup
          label="Status"
          info={tooltips.arm_status}
          options={STATUS_ORDER}
          labelOf={(s) => STATUS_LABEL[s]}
          titleOf={(s) => STATUS_HELP[s]}
          countOf={(s) => arms.filter((a) => a.status === s).length}
          value={statuses}
          onChange={setStatuses}
        />
        <ChipGroup
          label="Cell type"
          options={CELL_GROUP_ORDER}
          labelOf={(g) => CELL_GROUP_LABEL[g]}
          countOf={(g) => arms.filter((a) => a.cell_group === g).length}
          value={cellGroups}
          onChange={setCellGroups}
        />
        <ChipGroup
          label="Method"
          options={classOrder}
          labelOf={(c) => METHOD_CLASS_LABEL[c]}
          countOf={(c) => arms.filter((a) => a.method_class === c).length}
          value={classes}
          onChange={setClasses}
        />
        <ChipGroup
          label="Chemistry"
          options={familyOrder as unknown as string[]}
          labelOf={(f) => familyLabel.get(f) ?? f}
          countOf={(f) => arms.filter((a) => a.family === f).length}
          value={families}
          onChange={setFamilies}
        />
      </div>

      {det ? (
        <div className={styles.detBanner} role="status">
          {detHits === null
            ? "Loading the datasets that detected this protein…"
            : `Showing the ${detHits.set.size} dataset${detHits.set.size === 1 ? "" : "s"} that detected ${detHits.symbol} (${det}).`}
          <button type="button" className={styles.linkButton} onClick={() => setDet(null)}>
            show all datasets
          </button>
        </div>
      ) : null}

      <div className={styles.count}>
        {rowsCount} of {arms.length} datasets shown, from {nPapersShown} paper{nPapersShown === 1 ? "" : "s"}
        {selected.length > 0 ? ` · ${selected.length} selected` : ""}
        {selected.length > 0 ? (
          <button type="button" className={styles.linkButton} onClick={() => updateSelected([])}>
            clear selection
          </button>
        ) : null}
        <SortResetButton visible={sortKey !== null} onReset={resetSort} />
      </div>

      <div className={styles.tableScroll}>
        <table className={styles.table}>
          <thead>
            <tr>
              <th aria-label="Select" />
              {header("study", "Study")}
              {header("year", "Year")}
              {header("method", "Method")}
              {header("family", "Chemistry")}
              {header("sample", "Cell type / sample")}
              {header("n", "Proteins")}
              {header("overlap", "Surface overlap", false, tooltips.surface_overlap)}
              {header("status", "Status", false, tooltips.arm_status)}
            </tr>
          </thead>
          <tbody>{groups.flatMap((g) => paperRows(g))}</tbody>
        </table>
      </div>
    </details>
  );
}
