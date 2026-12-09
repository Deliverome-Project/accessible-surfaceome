/**
 * L1 review endpoints (invite identity, reading/submitting reviews),
 * standing-verdict roll-ups, site signatures, and review staleness checks.
 */
import {
  INVITE_HEADER,
  REVIEW_HEADER,
  armLabel,
  l1SiteLabel,
  siteDisplayArm,
  type L1ReviewRow,
  type L1Reviews,
  type L1Site,
} from "./types";

/** Resolve a magic invite code to its pre-filled reviewer name, if configured. */
export async function fetchL1InviteIdentity(
  apiBase: string,
  inviteToken: string,
): Promise<{ reviewer: string | null; auth_method: string } | null> {
  if (!inviteToken) return null;
  try {
    const res = await fetch(`${apiBase}/v1/l1-review/whoami`, {
      headers: { [INVITE_HEADER]: inviteToken },
      cache: "no-store",
    });
    if (!res.ok) return null;
    const body = (await res.json()) as { valid?: boolean; reviewer?: string | null; auth_method?: string };
    if (!body.valid) return null;
    return { reviewer: body.reviewer ?? null, auth_method: body.auth_method ?? "invite" };
  } catch {
    return null;
  }
}

/** Fetch reviews for /v1-review/: full list when an admin token is provided, otherwise
 *  public opt-in reviews from /v1/l1-review/public so reviewers see shared community notes. */
export async function fetchL1Reviews(apiBase: string, token = ""): Promise<L1Reviews | "unauthorized" | null> {
  try {
    if (token) {
      const res = await fetch(`${apiBase}/v1/l1-review`, {
        headers: { [REVIEW_HEADER]: token },
        cache: "no-store",
      });
      if (res.status === 401) return "unauthorized";
      if (!res.ok) return null;
      const body = (await res.json()) as L1Reviews;
      return { reviews: body.reviews ?? [], alt_tags: body.alt_tags ?? [] };
    }
    const res = await fetch(`${apiBase}/v1/l1-review/public`, { cache: "no-store" });
    if (!res.ok) return null;
    const body = (await res.json()) as L1Reviews;
    return { reviews: body.reviews ?? [], alt_tags: body.alt_tags ?? [] };
  } catch {
    return null;
  }
}

/** Writes need the reviewer's name (rate-limited per IP on the Worker, or unlimited with an invite code). */
export async function submitL1Review(
  apiBase: string,
  body: Record<string, unknown>,
  inviteToken = "",
): Promise<{ ok: true; id: string; created_at: string } | { ok: false; error: string }> {
  try {
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (inviteToken) headers[INVITE_HEADER] = inviteToken;
    const res = await fetch(`${apiBase}/v1/l1-review`, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
    });
    if (res.ok) {
      const ok = (await res.json().catch(() => ({}))) as { review_id?: string; suggestion_id?: string; created_at?: string };
      return { ok: true, id: ok.review_id ?? ok.suggestion_id ?? "", created_at: ok.created_at ?? new Date().toISOString() };
    }
    const err = (await res.json().catch(() => ({}))) as { error?: string };
    return { ok: false, error: err.error ?? `HTTP ${res.status}` };
  } catch (e) {
    return { ok: false, error: String(e) };
  }
}

/** Plain-language message for a review-write error code from the Worker. */
export function reviewErrorMessage(code: string): string {
  switch (code) {
    case "invalid_reviewer":
      return "Add your name above first (up to 80 characters).";
    case "turnstile_failed":
      return "The anti-bot check failed or expired. It has been reset: wait a moment, then submit again.";
    case "rate_limited":
      return "Too many submissions from this network in the last hour. Please try again shortly.";
    case "daily_limit_reached":
      return "Public submissions have reached today's safety cap. If you have an invite link, reopen it and submit again.";
    case "forbidden_origin":
      return "Submissions must come from the review page.";
    case "review_disabled":
      return "Saving reviews is not switched on for this API yet.";
    case "reason_required":
      return "Say why it is a no.";
    case "residue_required":
      return "Give the residue the tag goes after.";
    default:
      return code;
  }
}

/** What one verdict is a verdict on: a member, a reviewer and one of the member's tag
 *  sites — or the member as a whole, which is what a null `site_id` means. */
function reviewScope(r: L1ReviewRow): string {
  return `${r.design_id}\u0000${r.reviewer}\u0000${r.site_id ?? ""}`;
}

/** Each reviewer's latest verdict per design id (the review log is append-only). */
export function latestVerdicts(rows: readonly L1ReviewRow[]): Map<string, L1ReviewRow[]> {
  const latest = new Map<string, L1ReviewRow>();
  for (const r of [...rows].sort((a, b) => a.created_at.localeCompare(b.created_at))) {
    latest.set(reviewScope(r), r);
  }
  const out = new Map<string, L1ReviewRow[]>();
  for (const r of latest.values()) {
    const list = out.get(r.design_id) ?? [];
    list.push(r);
    out.set(r.design_id, list);
  }
  return out;
}

/** The reviews that still stand: each reviewer's last word on each scope. The log keeps
 *  every row, so an earlier verdict on the same scope is a changed mind, not a second
 *  opinion, and reads as one unless it is marked. */
export function standingReviewIds(rows: readonly L1ReviewRow[]): Set<string> {
  const latest = new Map<string, string>();
  for (const r of [...rows].sort((a, b) => a.created_at.localeCompare(b.created_at))) {
    latest.set(reviewScope(r), r.review_id);
  }
  return new Set(latest.values());
}

/** How a verdict's scope reads: the member as a whole for a null site id, otherwise the
 *  arm and where it inserts. A site id the current load no longer carries still names
 *  its arm, so an older row stays legible. */
export function reviewScopeLabel(
  siteId: string | null,
  sites: readonly L1Site[],
  orderedLength: number | null,
): string {
  if (!siteId) return "the member as a whole";
  const site = sites.find((s) => s.site_id === siteId);
  if (!site) return armLabel(siteId) ?? siteId;
  const label = siteDisplayArm(siteId, sites);
  return `${label ? `${label} — ` : ""}${l1SiteLabel(site, orderedLength)}${site.is_primary === false ? " (alternative)" : ""}`;
}

/** Canonical fingerprint of one tag site (matches the Worker's primary_site_signature format). */
export function l1SiteSignature(
  site: Pick<L1Site, "site_id" | "insert_after_residue" | "leader" | "cassette">,
): string {
  const ins = site.insert_after_residue == null ? "" : String(site.insert_after_residue);
  return `${site.site_id}:${ins}:${site.leader ?? ""}:${site.cassette ?? ""}`;
}

/** Canonical fingerprint of all primary tag sites on a member. */
export function l1PrimarySiteSignature(
  sites: readonly Pick<L1Site, "site_id" | "is_primary" | "insert_after_residue" | "leader" | "cassette">[],
): string {
  return sites
    .filter((s) => s.is_primary !== false)
    .map(l1SiteSignature)
    .sort()
    .join("|");
}

/**
 * Why a recorded review is out of date for the current member, or null when it still applies.
 * Flags both protein-sequence changes (`sequence_sha256`) and tag-location changes
 * (`site_signature`, removed `site_id`, or older `load_version` for pre-signature rows).
 */
export function reviewStaleReason(
  review: Pick<L1ReviewRow, "sequence_sha256" | "site_id" | "site_signature" | "load_version">,
  member: {
    sequence_sha256?: string | null;
    primary_site_signature?: string | null;
    sites?: readonly Pick<L1Site, "site_id" | "is_primary" | "insert_after_residue" | "leader" | "cassette">[];
  },
  currentLoadVersion?: string | null,
): string | null {
  if (review.sequence_sha256 && member.sequence_sha256 && review.sequence_sha256 !== member.sequence_sha256) {
    return "protein sequence changed";
  }
  if (review.site_signature) {
    if (member.sites) {
      if (review.site_id) {
        const cur = member.sites.find((s) => s.site_id === review.site_id);
        if (!cur) return "reviewed tag site was removed";
        if (l1SiteSignature(cur) !== review.site_signature) return "tag location changed";
      } else if (l1PrimarySiteSignature(member.sites) !== review.site_signature) {
        return "tag location changed";
      }
      return null;
    }
    if (member.primary_site_signature != null) {
      if (review.site_id) {
        const parts = member.primary_site_signature ? member.primary_site_signature.split("|") : [];
        if (!parts.includes(review.site_signature)) return "tag location changed";
      } else if (member.primary_site_signature !== review.site_signature) {
        return "tag location changed";
      }
      return null;
    }
  }
  if (review.site_id && member.sites && !member.sites.some((s) => s.site_id === review.site_id)) {
    return "reviewed tag site was removed";
  }
  if (currentLoadVersion && review.load_version && review.load_version !== currentLoadVersion) {
    return "older design load (tag site may have changed)";
  }
  return null;
}
