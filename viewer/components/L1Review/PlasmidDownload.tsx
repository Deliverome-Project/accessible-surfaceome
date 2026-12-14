"use client";

import { useEffect, useState } from "react";
import {
  fetchL1PlasmidIndex,
  l1PlasmidMapUrl,
  l1PlasmidReleaseUrl,
  l1PlasmidSiteId,
  type L1PlasmidIndex,
} from "../../lib/l1-design";

/**
 * "Plasmid (.gb)": the full p0076 plasmid map for the site on screen, from the public
 * site -> plasmid index. Renders nothing when the index lacks the site or cannot be read.
 */
export function PlasmidDownload({
  model,
  sites,
  className,
}: {
  model: { kind: string; site_id: string | null } | null | undefined;
  sites: readonly { site_id: string; is_primary?: boolean; status: string }[];
  className?: string;
}) {
  const [index, setIndex] = useState<L1PlasmidIndex | null>(null);
  useEffect(() => {
    let live = true;
    fetchL1PlasmidIndex().then((idx) => {
      if (live) setIndex(idx);
    });
    return () => {
      live = false;
    };
  }, []);
  const url = l1PlasmidMapUrl(index, l1PlasmidSiteId(model, sites));
  if (!url) return null;
  return (
    <a
      className={className}
      href={url}
      download
      title={`Full plasmid map (p0076 backbone + this insert), annotated GenBank. All maps: ${l1PlasmidReleaseUrl(index)}`}
    >
      Plasmid (.gb)
    </a>
  );
}
