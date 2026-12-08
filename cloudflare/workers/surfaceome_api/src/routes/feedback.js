// Community feedback submission, email moderation (signed GET + POST), and public list.

import { CACHE_TTL_SHORT, badRequest, htmlResponse, json } from "../lib/http.js";

import { hmacSign, sha256Hex, timingSafeEqualStr } from "../lib/crypto.js";

import { checkRateLimit } from "../lib/cache.js";

import {
  DELETED_AUTHOR_PLACEHOLDER,
  DELETED_MOD_PLACEHOLDER,
  claimBriefEmailSlot,
  escapeHtml,
  feedbackEmailHtml,
  isMissingThreadColumn,
  looksLikeEmail,
  makeBriefSessionToken,
  moderateHtmlPage,
  removeOrTombstonePublicNote,
  sanitizeComment,
  sendFeedbackEmail,
  verifyBriefSessionToken,
} from "./feedback_render.js";

export {
  escapeHtml,
  feedbackEmailHtml,
  looksLikeEmail,
  makeBriefSessionToken,
  moderateHtmlPage,
  sanitizeComment,
  sendFeedbackEmail,
  verifyBriefSessionToken,
};

// Verify a Cloudflare Turnstile token against the siteverify endpoint.
// Returns true on success, false on failure (does NOT throw — caller
// decides response code).
export async function verifyTurnstile(token, secret, remoteIp) {
  if (!token || !secret) return false;
  const body = new URLSearchParams({ secret, response: token });
  if (remoteIp) body.set("remoteip", remoteIp);
  try {
    const r = await fetch(
      "https://challenges.cloudflare.com/turnstile/v0/siteverify",
      { method: "POST", body },
    );
    const j = await r.json();
    return !!j.success;
  } catch {
    return false;
  }
}

const SECTION_ID_RE = /^[A-Za-z0-9_-]{1,80}$/;
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function sanitizeQuote(s, maxLen) {
  const cleaned = String(s ?? "")
    .replace(/<[^>]*>/g, "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, maxLen);
  return cleaned || null;
}

async function fetchPublicNoteById(env, id) {
  try {
    return await env.DB.prepare(
      `SELECT id, gene_symbol, submitter_name, comment, section_id, section_title, parent_id
       FROM feedback_public WHERE id = ?`,
    ).bind(id).first();
  } catch (err) {
    if (!isMissingThreadColumn(err)) throw err;
    const legacy = await env.DB.prepare(
      `SELECT id, gene_symbol, submitter_name, comment FROM feedback_public WHERE id = ?`,
    ).bind(id).first();
    return legacy ? { ...legacy, section_id: null, section_title: null, parent_id: null } : null;
  }
}

export async function handleFeedbackSubmit(request, env, url, ctx = null) {
  // Parse + validate body.
  let body;
  try {
    body = await request.json();
  } catch {
    return badRequest("invalid_json");
  }
  const gene = String(body.gene ?? "").trim();
  // Allow lowercase to match mixed-case HGNC symbols (e.g. C11orf24), same as handleFeedbackPublic.
  if (!/^[A-Za-z0-9-]{1,30}$/.test(gene)) return badRequest("invalid_gene");
  const name = String(body.name ?? "").trim();
  if (name.length < 1 || name.length > 80) return badRequest("invalid_name");
  const email = String(body.email ?? "").trim();
  if (email && !looksLikeEmail(email)) return badRequest("invalid_email");
  const subject = String(body.subject ?? "").trim();
  if (subject.length < 1 || subject.length > 200) return badRequest("invalid_subject");
  const comment = String(body.comment ?? "").trim();
  if (comment.length < 1 || comment.length > 4000) return badRequest("invalid_comment");

  let sectionId = String(body.section_id ?? "").trim() || null;
  if (sectionId && !SECTION_ID_RE.test(sectionId)) return badRequest("invalid_section");
  let sectionTitle = String(body.section_title ?? "").trim().slice(0, 160) || null;
  const parentId = String(body.parent_id ?? "").trim() || null;
  if (parentId && !UUID_RE.test(parentId)) return badRequest("invalid_parent");
  const quoteExact = sanitizeQuote(body.quote_exact, 400);
  const quotePrefix = quoteExact ? sanitizeQuote(body.quote_prefix, 80) : null;
  const quoteSuffix = quoteExact ? sanitizeQuote(body.quote_suffix, 80) : null;

  // Validate reply target against approved public comments for this same gene/document.
  let parentNote = null;
  if (parentId) {
    parentNote = await fetchPublicNoteById(env, parentId);
    if (!parentNote || String(parentNote.gene_symbol).toLowerCase() !== gene.toLowerCase()) {
      return badRequest("invalid_parent");
    }
    if (!sectionId && parentNote.section_id) sectionId = parentNote.section_id;
    if (!sectionTitle && parentNote.section_title) sectionTitle = parentNote.section_title;
  }

  // Turnstile (or 24h verified-browser session token on BRIEF-* pages).
  const isBrief = gene.toUpperCase().startsWith("BRIEF-");
  const tToken = String(body.turnstile_token ?? "");
  const remoteIp = request.headers.get("CF-Connecting-IP") ?? null;
  const sessionOk = isBrief
    && await verifyBriefSessionToken(body.session_token, env.MAGIC_LINK_SECRET);
  if (!sessionOk) {
    const ok = await verifyTurnstile(tToken, env.TURNSTILE_SECRET_KEY, remoteIp);
    if (!ok) return badRequest("turnstile_failed");
  }

  // Rate-limit by IP-hash (per day salt = today's UTC date).
  // Review brief pages allow 60 inline comments/hr per IP (so a thorough reviewer can
  // annotate freely in one sitting while Turnstile + IP caps still block spam bots).
  const day = new Date().toISOString().slice(0, 10);
  const ipHash = await sha256Hex(`${remoteIp ?? "0"}|${day}`);
  const under = await checkRateLimit(
    env.FEEDBACK_RATELIMIT,
    ipHash,
    isBrief ? { prefix: "briefrl", max: 60 } : { prefix: "rl", max: 5 },
  );
  if (!under) {
    return json({ error: "rate_limited" }, { status: 429, ttl: 0 });
  }

  // Insert (resilient if feedback_threads_v1_private.sql has not been applied yet).
  const id = crypto.randomUUID();
  const [approveToken, editToken, briefSession] = await Promise.all([
    hmacSign(env.MAGIC_LINK_SECRET, id),
    hmacSign(env.MAGIC_LINK_SECRET, `${id}:edit`),
    isBrief ? makeBriefSessionToken(env.MAGIC_LINK_SECRET) : Promise.resolve(null),
  ]);
  const publicRequested = body.public_requested ? 1 : 0;
  // Review brief public comments go live immediately so reviewers can reply to each other
  // in real time (with 1-click "Remove from page" post-moderation in maintainer email).
  const autoPublish = isBrief && publicRequested === 1;
  const initialStatus = autoPublish ? "approved_public" : "pending";
  const uniprotAcc = String(body.uniprot_acc ?? "") || null;
  const referrer = String(body.referrer ?? "") || null;
  const userAgent = String(body.user_agent ?? "") || null;
  const siteVersion = String(body.site_version ?? "") || null;

  const insertPrivate = async () => {
    try {
      await env.FEEDBACK_DB.prepare(
        `INSERT INTO feedback (
           id, gene_symbol, uniprot_acc, submitter_name, submitter_email,
           subject, comment, public_requested, status, referrer, user_agent,
           site_version, ip_hash, approve_token,
           section_id, section_title, parent_id,
           quote_exact, quote_prefix, quote_suffix
         ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      ).bind(
        id, gene, uniprotAcc, name, email, subject, comment, publicRequested,
        initialStatus, referrer, userAgent, siteVersion, ipHash, approveToken,
        sectionId, sectionTitle, parentId,
        quoteExact, quotePrefix, quoteSuffix,
      ).run();
    } catch (err) {
      if (!isMissingThreadColumn(err)) throw err;
      await env.FEEDBACK_DB.prepare(
        `INSERT INTO feedback (
           id, gene_symbol, uniprot_acc, submitter_name, submitter_email,
           subject, comment, public_requested, status, referrer, user_agent,
           site_version, ip_hash, approve_token
         ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      ).bind(
        id, gene, uniprotAcc, name, email, subject, comment, publicRequested,
        initialStatus, referrer, userAgent, siteVersion, ipHash, approveToken,
      ).run();
    }
  };

  const insertPublic = async () => {
    const sanitized = sanitizeComment(comment);
    try {
      await env.DB.prepare(
        `INSERT OR IGNORE INTO feedback_public
           (id, gene_symbol, submitter_name, comment,
            section_id, section_title, parent_id,
            quote_exact, quote_prefix, quote_suffix)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      ).bind(
        id, gene, name, sanitized,
        sectionId, sectionTitle, parentId,
        quoteExact, quotePrefix, quoteSuffix,
      ).run();
    } catch (err) {
      if (!isMissingThreadColumn(err)) throw err;
      await env.DB.prepare(
        `INSERT OR IGNORE INTO feedback_public (id, gene_symbol, submitter_name, comment)
         VALUES (?, ?, ?, ?)`,
      ).bind(id, gene, name, sanitized).run();
    }
  };

  await (autoPublish ? Promise.all([insertPrivate(), insertPublic()]) : insertPrivate());

  // Email notify maintainer (coalesced to 1 email per reviewer per 6h on BRIEF-* pages
  // to stay well within Resend quotas during comment bursts; all rows are always saved in D1).
  const shouldEmail = !isBrief || await claimBriefEmailSlot(env.FEEDBACK_RATELIMIT, {
    gene,
    ipHash,
    name,
    isPrivate: publicRequested === 0,
  });
  if (shouldEmail) {
    const prefix = url.pathname.startsWith("/surfaceome/") ? "/surfaceome" : "";
    const base = `${url.protocol}//${url.host}${prefix}`;
    const approvePublicUrl =
      `${base}/v1/feedback/moderate?id=${encodeURIComponent(id)}` +
      `&action=public&t=${encodeURIComponent(await hmacSign(env.MAGIC_LINK_SECRET, id + ":public"))}`;
    const discardUrl =
      `${base}/v1/feedback/moderate?id=${encodeURIComponent(id)}` +
      `&action=discard&t=${encodeURIComponent(await hmacSign(env.MAGIC_LINK_SECRET, id + ":discard"))}`;

    // Fire Resend email in background via ctx.waitUntil so comment submission returns
    // immediately after D1 writes (~100ms) instead of blocking ~1s on the email API.
    const emailPromise = sendFeedbackEmail({
      apiKey: env.RESEND_API_KEY,
      from: env.MAINTAINER_EMAIL,
      to: env.MAINTAINER_EMAIL,
      replyTo: email || undefined,
      subject,
      html: feedbackEmailHtml({
        rec: {
          gene_symbol: gene, submitter_name: name, submitter_email: email,
          subject, comment, public_requested: publicRequested,
          section_id: sectionId, section_title: sectionTitle, parent_id: parentId,
          quote_exact: quoteExact, quote_prefix: quotePrefix, quote_suffix: quoteSuffix,
          referrer: String(body.referrer ?? ""),
          user_agent: String(body.user_agent ?? ""),
          site_version: String(body.site_version ?? ""),
        },
        base, approvePublicUrl, discardUrl, parentNote, autoPublished: autoPublish,
      }),
    });
    if (ctx && typeof ctx.waitUntil === "function") {
      ctx.waitUntil(emailPromise);
    } else {
      await emailPromise;
    }
  }

  return json(
    {
      ok: true,
      id,
      edit_token: editToken,
      published: autoPublish,
      session_token: briefSession?.token ?? null,
      session_expires_at: briefSession?.expiresAt ?? null,
    },
    { status: 200, ttl: 0 },
  );
}

export async function verifyModerateRequest(env, { id, action, t }) {
  if (!id || !action || !t) {
    return {
      error: htmlResponse(
        moderateHtmlPage({
          title: "Invalid link",
          message: "This moderation link is missing required parameters.",
        }),
        { status: 400 },
      ),
    };
  }
  if (action !== "public" && action !== "discard") {
    return {
      error: htmlResponse(
        moderateHtmlPage({
          title: "Invalid link",
          message: "Unknown action.",
        }),
        { status: 400 },
      ),
    };
  }
  const expected = await hmacSign(env.MAGIC_LINK_SECRET, `${id}:${action}`);
  if (!timingSafeEqualStr(expected, t)) {
    return {
      error: htmlResponse(
        moderateHtmlPage({
          title: "Invalid link",
          message: "This link is invalid or has been tampered with.",
        }),
        { status: 403 },
      ),
    };
  }

  let row;
  try {
    row = await env.FEEDBACK_DB.prepare(
      `SELECT id, gene_symbol, submitter_name, comment, status,
              section_id, section_title, parent_id,
              quote_exact, quote_prefix, quote_suffix
       FROM feedback WHERE id = ?`,
    ).bind(id).first();
  } catch (err) {
    if (!isMissingThreadColumn(err)) throw err;
    const legacy = await env.FEEDBACK_DB.prepare(
      "SELECT id, gene_symbol, submitter_name, comment, status FROM feedback WHERE id = ?",
    ).bind(id).first();
    row = legacy
      ? {
          ...legacy,
          section_id: null, section_title: null, parent_id: null,
          quote_exact: null, quote_prefix: null, quote_suffix: null,
        }
      : null;
  }
  if (!row) {
    return {
      error: htmlResponse(
        moderateHtmlPage({
          title: "Not found",
          message: "We couldn't find that submission.",
        }),
        { status: 404 },
      ),
    };
  }
  // Allow discarding even an already-published row (post-moderation takedown for BRIEF-*).
  if (row.status !== "pending" && !(action === "discard" && row.status === "approved_public")) {
    return {
      error: htmlResponse(
        moderateHtmlPage({
          title: "Already handled",
          message: `This submission was already marked "${row.status}".`,
        }),
      ),
    };
  }
  return { row, id, action, t };
}

// GET never mutates D1 so email link-scanners (Safe Links, Proofpoint, etc.)
// cannot auto-approve or auto-discard pending submissions on prefetch.
export async function handleFeedbackModerate(env, url) {
  const id = url.searchParams.get("id");
  const action = url.searchParams.get("action");
  const t = url.searchParams.get("t");
  const checked = await verifyModerateRequest(env, { id, action, t });
  if (checked.error) return checked.error;
  const { row } = checked;
  const isDiscard = action === "discard";
  return htmlResponse(
    moderateHtmlPage({
      title: isDiscard ? "Confirm discard" : "Confirm publish",
      message: isDiscard
        ? `Discard the submission about ${row.gene_symbol} from ${row.submitter_name}?`
        : `Approve and publish ${row.submitter_name}'s note on ${row.gene_symbol} to the public gene page?`,
      accent: isDiscard ? "#6f5d5a" : "#922038",
      form: {
        id,
        action,
        t,
        buttonLabel: isDiscard ? "Confirm discard" : "Confirm & publish",
      },
    }),
  );
}

export async function handleFeedbackModeratePost(request, env, url) {
  let id = url.searchParams.get("id");
  let action = url.searchParams.get("action");
  let t = url.searchParams.get("t");
  const ct = request.headers.get("Content-Type") ?? "";
  if (ct.includes("application/x-www-form-urlencoded")) {
    const params = new URLSearchParams(await request.text());
    id = params.get("id") ?? id;
    action = params.get("action") ?? action;
    t = params.get("t") ?? t;
  }
  const checked = await verifyModerateRequest(env, { id, action, t });
  if (checked.error) return checked.error;
  const { row } = checked;

  if (action === "discard") {
    if (row.status === "approved_public") {
      await removeOrTombstonePublicNote(env, id, DELETED_MOD_PLACEHOLDER);
    }
    await env.FEEDBACK_DB.prepare(
      "UPDATE feedback SET status = 'discarded', moderated_at = datetime('now') WHERE id = ?",
    ).bind(id).run();
    return htmlResponse(
      moderateHtmlPage({
        title: row.status === "approved_public" ? "Removed from page" : "Discarded",
        message: row.status === "approved_public"
          ? `${row.submitter_name}'s comment on ${row.gene_symbol} has been removed from the public page.`
          : `The submission about ${row.gene_symbol} from ${row.submitter_name} has been discarded.`,
        accent: "#6f5d5a",
      }),
    );
  }

  // action === 'public' — copy sanitized subset to public DB, then mark approved.
  const sanitized = sanitizeComment(row.comment);
  try {
    await env.DB.prepare(
      `INSERT OR IGNORE INTO feedback_public
         (id, gene_symbol, submitter_name, comment,
          section_id, section_title, parent_id,
          quote_exact, quote_prefix, quote_suffix)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
    ).bind(
      row.id, row.gene_symbol, row.submitter_name, sanitized,
      row.section_id ?? null, row.section_title ?? null, row.parent_id ?? null,
      row.quote_exact ?? null, row.quote_prefix ?? null, row.quote_suffix ?? null,
    ).run();
  } catch (err) {
    if (!isMissingThreadColumn(err)) throw err;
    await env.DB.prepare(
      `INSERT OR IGNORE INTO feedback_public (id, gene_symbol, submitter_name, comment)
       VALUES (?, ?, ?, ?)`,
    ).bind(row.id, row.gene_symbol, row.submitter_name, sanitized).run();
  }
  await env.FEEDBACK_DB.prepare(
    "UPDATE feedback SET status = 'approved_public', moderated_at = datetime('now') WHERE id = ?",
  ).bind(id).run();
  return htmlResponse(
    moderateHtmlPage({
      title: "Approved & published",
      message: `${row.submitter_name}'s note on ${row.gene_symbol} is now visible on the page.`,
    }),
  );
}

export async function handleFeedbackPublic(env, url) {
  const gene = url.searchParams.get("gene");
  // Allow lowercase: some HGNC symbols are mixed-case (the Cxorf class,
  // e.g. C11orf24), and gene_symbol is matched COLLATE NOCASE below.
  if (!gene || !/^[A-Za-z0-9-]{1,30}$/.test(gene)) {
    return badRequest("invalid_gene");
  }
  let rows;
  try {
    rows = await env.DB.prepare(
      `SELECT id, submitter_name, comment, approved_at,
              section_id, section_title, parent_id,
              quote_exact, quote_prefix, quote_suffix
       FROM feedback_public
       WHERE gene_symbol = ? COLLATE NOCASE
       ORDER BY approved_at ASC
       LIMIT 200`,
    ).bind(gene).all();
  } catch (err) {
    if (!isMissingThreadColumn(err)) throw err;
    rows = await env.DB.prepare(
      `SELECT id, submitter_name, comment, approved_at
       FROM feedback_public
       WHERE gene_symbol = ? COLLATE NOCASE
       ORDER BY approved_at DESC
       LIMIT 200`,
    ).bind(gene).all();
  }
  // Review briefs publish live immediately, so bypass edge cache (ttl: 0) for instant updates.
  const isBrief = gene.toUpperCase().startsWith("BRIEF-");
  return json({ gene, notes: rows.results }, { ttl: isBrief ? 0 : CACHE_TTL_SHORT });
}

// Author self-service edit using the per-comment HMAC edit_token returned on submit.
export async function handleFeedbackEdit(request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return badRequest("invalid_json");
  }
  const id = String(body.id ?? "").trim();
  const editToken = String(body.edit_token ?? "").trim();
  const comment = String(body.comment ?? "").trim();
  if (!UUID_RE.test(id)) return badRequest("invalid_id");
  if (!editToken) return json({ error: "unauthorized" }, { status: 403, ttl: 0 });
  if (comment.length < 1 || comment.length > 4000) return badRequest("invalid_comment");

  const expected = await hmacSign(env.MAGIC_LINK_SECRET, `${id}:edit`);
  if (!timingSafeEqualStr(expected, editToken)) {
    return json({ error: "unauthorized" }, { status: 403, ttl: 0 });
  }

  const row = await env.FEEDBACK_DB.prepare(
    "SELECT id, status FROM feedback WHERE id = ?",
  ).bind(id).first();
  if (!row || row.status === "discarded" || row.status === "deleted_by_author") {
    return json({ error: "not_found" }, { status: 404, ttl: 0 });
  }

  const sanitized = sanitizeComment(comment);
  await env.FEEDBACK_DB.prepare(
    "UPDATE feedback SET comment = ? WHERE id = ?",
  ).bind(comment, id).run();
  if (row.status === "approved_public") {
    await env.DB.prepare(
      "UPDATE feedback_public SET comment = ? WHERE id = ?",
    ).bind(sanitized, id).run();
  }
  return json({ ok: true, id, comment: sanitized }, { status: 200, ttl: 0 });
}

// Author self-service delete using the per-comment HMAC edit_token returned on submit.
export async function handleFeedbackDelete(request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return badRequest("invalid_json");
  }
  const id = String(body.id ?? "").trim();
  const editToken = String(body.edit_token ?? "").trim();
  if (!UUID_RE.test(id)) return badRequest("invalid_id");
  if (!editToken) return json({ error: "unauthorized" }, { status: 403, ttl: 0 });

  const expected = await hmacSign(env.MAGIC_LINK_SECRET, `${id}:edit`);
  if (!timingSafeEqualStr(expected, editToken)) {
    return json({ error: "unauthorized" }, { status: 403, ttl: 0 });
  }

  const [removal] = await Promise.all([
    removeOrTombstonePublicNote(env, id, DELETED_AUTHOR_PLACEHOLDER),
    env.FEEDBACK_DB.prepare(
      "UPDATE feedback SET status = 'deleted_by_author', moderated_at = datetime('now') WHERE id = ?",
    ).bind(id).run(),
  ]);
  return json(
    {
      ok: true,
      id,
      tombstoned: removal.tombstoned,
      comment: removal.comment,
      parent_cleaned: removal.parentCleaned,
    },
    { status: 200, ttl: 0 },
  );
}
