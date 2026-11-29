/*
 * Membrane-orientation math for the structure viewer.
 * ------------------------------------------------------------
 * Rotates an AlphaFold PDB so the membrane plane is horizontal,
 * extracellular side up, TM region centered at the origin. Ported
 * verbatim from the deliverome-internal structure-site viewer
 * (cloudflare/surfaceome_structure_site_viewer/deploy_static/
 * index.html, ~lines 3594–3863).
 *
 * Browser-safe (no node imports) so the client-side 3Dmol viewer
 * can call it directly.
 */
export * from "./structure-orientation/membrane-orientation";
export * from "./structure-orientation/superpose";
