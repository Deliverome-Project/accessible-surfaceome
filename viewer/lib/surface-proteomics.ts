/**
 * Published cell-surface proteomics studies (S3E8 study compendium).
 *
 * Static files built by `scripts/build/build_surface_proteomics_studies.py`
 * into `public/data/surface-proteomics/`:
 *   - `studies.json` — snapshot provenance + one entry per study arm
 *     (`arms[i]` has index `i`).
 *   - `presence/{NN}.json` — base UniProt accession → symbol, deep-dive flag
 *     and the arm indices it was listed in, sharded by `shardOf`.
 *   - `methods.json` — per-arm methods and source detail, keyed by arm id.
 *
 * Joins are on UniProt accession (isoform suffix stripped), never on symbol.
 * Only `core` / `provisional` arms count as surface detections; the rest are
 * shown but labeled (held, below the reference-overlap screen, a comparator,
 * or another condition of a counted study's samples). Whole-lysate arms are
 * left out of the data entirely.
 */
export * from "./surface-proteomics/types";
export * from "./surface-proteomics/labels-and-rules";
export * from "./surface-proteomics/loader";
