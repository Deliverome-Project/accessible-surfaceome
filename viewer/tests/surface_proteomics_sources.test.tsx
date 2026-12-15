/*
 *   npx --yes tsx --import ./tests/helpers/register.mjs --test tests/surface_proteomics_sources.test.tsx
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { ArmSources } from "../components/StudiesExplorer/StudiesExplorer";
import { tooltips } from "../lib/tooltips";
import type { StudyArm } from "../lib/surface-proteomics";

const LIST = { name: "Deliverome_surface_proteomics_studies_sweep-v12.xlsx", url: "https://drive.google.com/file/d/X/view" };
const arm = (o: Partial<StudyArm>) => ({ repository: null, repository_ids: [], ...o }) as unknown as StudyArm;

test("a dataset links its raw-data deposit without linking the legacy study workbook", () => {
  const html = renderToStaticMarkup(
    <ArmSources
      arm={arm({
        sheet_tab: "sucam-2026",
        raw_data: {
          flag: "raw_public",
          repository: "PRIDE",
          accessions: ["PXD068779"],
          url: "https://www.ebi.ac.uk/pride/archive/projects/PXD068779",
        },
      })}
      studyList={LIST}
    />,
  );
  assert.doesNotMatch(html, /drive\.google\.com/);
  assert.doesNotMatch(html, /Study list/);
  assert.match(html, /href="https:\/\/www.ebi.ac.uk\/pride\/archive\/projects\/PXD068779"/);
  assert.match(html, /raw files/);
});

test("no deposit reads as not deposited, without a link", () => {
  const html = renderToStaticMarkup(
    <ArmSources arm={arm({ sheet_tab: null, raw_data: { flag: "raw_not_deposited" } })} studyList={LIST} />,
  );
  assert.match(html, /raw data not deposited/);
  assert.doesNotMatch(html, /<a /);
});

test("Deliverome R2 raw-data mirror links both Deliverome R2 and the original repository", () => {
  const html = renderToStaticMarkup(
    <ArmSources
      arm={arm({
        sheet_tab: "werner-jmml-cd34-2025",
        repository: "PRIDE",
        repository_ids: ["PXD052910"],
        raw_data: {
          flag: "raw_public",
          repository: "Deliverome R2",
          accessions: ["PXD052910"],
          url: "https://data.deliverome.org/surface-proteomics/werner-jmml-cd34-2025/index.html",
        },
      })}
      studyList={LIST}
    />,
  );
  assert.match(html, /href="https:\/\/data\.deliverome\.org\/surface-proteomics\/werner-jmml-cd34-2025\/index\.html"[^>]*>Deliverome R2<\/a>: raw files/);
  assert.match(html, /href="https:\/\/proteomecentral\.proteomexchange\.org\/cgi\/GetDataset\?ID=PXD052910"[^>]*>PRIDE PXD052910<\/a>/);
});

test("Deliverome R2 author-shared deposit links directly even with no repository accession", () => {
  const html = renderToStaticMarkup(
    <ArmSources
      arm={arm({
        sheet_tab: "sugden-jurkat-silica-2017",
        repository: "Deliverome R2",
        repository_ids: [],
        raw_data: {
          flag: "processed_only",
          repository: "Deliverome R2",
          accessions: [],
          url: "https://data.deliverome.org/surface-proteomics/sugden-jurkat-silica-2017/index.html",
        },
      })}
      studyList={LIST}
    />,
  );
  assert.match(
    html,
    /href="https:\/\/data\.deliverome\.org\/surface-proteomics\/sugden-jurkat-silica-2017\/index\.html"[^>]*>Deliverome R2<\/a>: processed files only, no raw files/,
  );
});

test("surface overlap and reference are defined", () => {
  const ov = renderToStaticMarkup(<>{tooltips.surface_overlap}</>);
  assert.match(ov, /Canonical or Likely/);
  assert.match(ov, /20%/);
  assert.match(renderToStaticMarkup(<>{tooltips.reference}</>), /Canonical and Likely/);
});
