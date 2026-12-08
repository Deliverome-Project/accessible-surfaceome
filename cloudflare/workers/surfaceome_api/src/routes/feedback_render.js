// HTML escaping, comment sanitization, Resend delivery, session tokens, and templates
// for /v1/feedback/* endpoints. Kept separate from feedback.js so route handlers stay
// compact and under the repo's 600-line file-size ratchet.

import { hmacSign, timingSafeEqualStr } from "../lib/crypto.js";

export const DELETED_SUBMITTER_NAME = "[deleted]";
export const DELETED_AUTHOR_PLACEHOLDER = "[Comment deleted by author]";
export const DELETED_MOD_PLACEHOLDER = "[Comment removed by moderator]";
const BRIEF_SESSION_TTL_SEC = 24 * 60 * 60;
const BRIEF_EMAIL_COOLDOWN_SEC = 6 * 60 * 60;

// Coalesce burst Resend alerts on BRIEF-* pages to at most 1 email per reviewer per 6h
// (keyed by gene + ipHash + normalized name, with a separate slot for private notes).
export async function claimBriefEmailSlot(kv, { gene, ipHash, name, isPrivate }) {
  if (!kv) return true;
  const norm = String(name ?? "").toLowerCase().replace(/[^a-z0-9]+/g, "").slice(0, 32) || "anon";
  const scope = isPrivate ? "priv" : "pub";
  const key = `briefemail:${scope}:${String(gene).toUpperCase()}:${ipHash}:${norm}`;
  try {
    if (await kv.get(key)) return false;
    await kv.put(key, "1", { expirationTtl: BRIEF_EMAIL_COOLDOWN_SEC });
    return true;
  } catch {
    return true;
  }
}

// Issue an HMAC-signed 24h verified-browser token after a successful Turnstile solve
// on a BRIEF-* review page so reviewers don't re-run Turnstile on every comment/reply.
export async function makeBriefSessionToken(secret, nowMs = Date.now()) {
  if (!secret) return null;
  const exp = Math.floor(nowMs / 1000) + BRIEF_SESSION_TTL_SEC;
  const sig = await hmacSign(secret, `brief-session:${exp}`);
  return { token: `${exp}.${sig}`, expiresAt: exp * 1000 };
}

export async function verifyBriefSessionToken(token, secret, nowMs = Date.now()) {
  if (typeof token !== "string" || !secret) return false;
  const dot = token.indexOf(".");
  if (dot <= 0) return false;
  const expStr = token.slice(0, dot);
  if (!/^\d{9,12}$/.test(expStr)) return false;
  const exp = Number(expStr);
  if (exp < Math.floor(nowMs / 1000)) return false;
  const expected = await hmacSign(secret, `brief-session:${exp}`);
  return timingSafeEqualStr(expected, token.slice(dot + 1));
}

const THREAD_COLS = [
  "section_id", "section_title", "parent_id",
  "quote_exact", "quote_prefix", "quote_suffix",
];

export function isMissingThreadColumn(err) {
  const msg = String(err?.message ?? err).toLowerCase();
  return (msg.includes("no such column") || msg.includes("no column named"))
    && THREAD_COLS.some((c) => msg.includes(c));
}

export async function removeOrTombstonePublicNote(env, id, placeholder) {
  let parentId = null;
  let childCount = 0;
  try {
    const [selfRow, kidsRow] = await Promise.all([
      env.DB.prepare("SELECT parent_id FROM feedback_public WHERE id = ?").bind(id).first(),
      env.DB.prepare("SELECT COUNT(*) AS n FROM feedback_public WHERE parent_id = ?").bind(id).first(),
    ]);
    parentId = selfRow?.parent_id ?? null;
    childCount = Number(kidsRow?.n ?? 0);
  } catch (err) {
    if (!isMissingThreadColumn(err)) throw err;
  }

  if (childCount > 0) {
    await env.DB.prepare(
      "UPDATE feedback_public SET submitter_name = ?, comment = ? WHERE id = ?",
    ).bind(DELETED_SUBMITTER_NAME, placeholder, id).run();
    return { tombstoned: true, comment: placeholder, parentCleaned: null };
  }

  await env.DB.prepare("DELETE FROM feedback_public WHERE id = ?").bind(id).run();

  // If this was the final reply under an already-deleted parent tombstone, remove the empty tombstone.
  let parentCleaned = null;
  if (parentId) {
    try {
      const [pRow, remRow] = await Promise.all([
        env.DB.prepare("SELECT id, submitter_name FROM feedback_public WHERE id = ?").bind(parentId).first(),
        env.DB.prepare("SELECT COUNT(*) AS n FROM feedback_public WHERE parent_id = ?").bind(parentId).first(),
      ]);
      if (pRow && pRow.submitter_name === DELETED_SUBMITTER_NAME && Number(remRow?.n ?? 0) === 0) {
        await env.DB.prepare("DELETE FROM feedback_public WHERE id = ?").bind(parentId).run();
        parentCleaned = parentId;
      }
    } catch (err) {
      if (!isMissingThreadColumn(err)) throw err;
    }
  }
  return { tombstoned: false, comment: null, parentCleaned };
}

export function sanitizeComment(s) {
  return String(s ?? "")
    .replace(/<[^>]*>/g, "")
    .replace(/\r\n/g, "\n")
    .replace(/[ \t]+\n/g, "\n")
    .trim()
    .slice(0, 4000);
}

// Cheap email-shape check. Real validation lives at the auth layer
// (we never auto-trust the address); this is just "does it look like
// an email at all".
export function looksLikeEmail(s) {
  return typeof s === "string" && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(s);
}

// HTML-escape a string for safe embedding in the moderate-confirmation
// page and the Resend email body.
export function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

export async function sendFeedbackEmail({ apiKey, from, to, replyTo, subject, html }) {
  try {
    const r = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: {
        "Authorization": `Bearer ${apiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        from,
        to: [to],
        reply_to: replyTo ? [replyTo] : undefined,
        subject,
        html,
      }),
    });
    if (!r.ok) {
      console.error("Resend send failed:", r.status, await r.text());
      return false;
    }
    return true;
  } catch (err) {
    console.error("Resend send error:", err);
    return false;
  }
}

// Compose the email body sent to the maintainer.
export function feedbackEmailHtml({ rec, base, approvePublicUrl, discardUrl, parentNote = null, autoPublished = false }) {
  const visibility = autoPublished
    ? "Public (live on the review page — click Remove below if moderation is needed)"
    : rec.public_requested
      ? "Public requested (will appear on the page once you click Approve)"
      : "Private (Deliverome team only — do not publish)";
  const sectionRow = rec.section_title || rec.section_id
    ? `<p><strong>Section:</strong> ${escapeHtml(rec.section_title || rec.section_id)}</p>`
    : "";
  const quoteRow = rec.quote_exact
    ? `<p style="background:#fbfaf8;border-left:3px solid #922038;padding:0.55em 0.9em;margin:0.75em 0;color:#2a2122;font-style:italic">
         &ldquo;${escapeHtml(rec.quote_exact)}&rdquo;
       </p>`
    : "";
  const parentRow = parentNote
    ? `<p style="background:#fbfaf8;border-left:3px solid #922038;padding:0.6em 0.9em;margin:0.8em 0;color:#6f5d5a">
         <strong>Replying to ${escapeHtml(parentNote.submitter_name)}:</strong><br/>
         ${escapeHtml(String(parentNote.comment ?? "").slice(0, 280))}
       </p>`
    : "";
  const emailDisplay = rec.submitter_email
    ? `&lt;${escapeHtml(rec.submitter_email)}&gt;`
    : "(no e-mail provided)";
  const additional = `
    <p><strong>Additional information</strong></p>
    <ul style="line-height: 1.5">
      <li>Visibility: <strong>${escapeHtml(visibility)}</strong></li>
      <li>Referred from: <code>${escapeHtml(rec.referrer || "—")}</code></li>
      <li>User browser: <code>${escapeHtml(rec.user_agent || "—")}</code></li>
      <li>Website version: <code>${escapeHtml(rec.site_version || "—")}</code></li>
    </ul>
  `;
  const publicBtn = rec.public_requested && !autoPublished
    ? `<a href="${approvePublicUrl}"
          style="background:#922038;color:#fff;padding:0.7em 1.2em;
                 border-radius:999px;text-decoration:none;
                 display:inline-block;margin-right:0.6em;">
         Approve as public
       </a>`
    : "";
  const discardLabel = autoPublished ? "Remove from page" : "Discard";
  return `
    <div style="font-family:system-ui,sans-serif;color:#1f1718;
                max-width:640px;margin:0 auto;line-height:1.55">
      <h2 style="margin-top:0">New feedback for ${escapeHtml(rec.gene_symbol)}</h2>
      <p style="color:#6f5d5a;margin:0 0 1em">
        From <strong>${escapeHtml(rec.submitter_name)}</strong>
        ${emailDisplay}
      </p>
      <p><strong>Subject:</strong> ${escapeHtml(rec.subject)}</p>
      ${sectionRow}
      ${quoteRow}
      ${parentRow}
      <p style="white-space:pre-wrap;border-left:3px solid #e5ded3;
                padding-left:1em;color:#1f1718">
        ${escapeHtml(rec.comment)}
      </p>
      ${additional}
      <p style="margin-top:2em">
        ${publicBtn}
        <a href="${discardUrl}"
           style="color:#6f5d5a;text-decoration:underline;
                  display:inline-block;padding:0.7em 0">
          ${discardLabel}
        </a>
      </p>
      <p style="color:#80706a;font-size:0.85em;margin-top:2em">
        ${rec.submitter_email
          ? "Reply directly to this e-mail to respond to the submitter (their address is set as Reply-To)."
          : "No e-mail was provided by the submitter."}
      </p>
      ${String(rec.gene_symbol || "").toUpperCase().startsWith("BRIEF-")
        ? `<p style="color:#80706a;font-size:0.82em;margin-top:0.5em">
             Further ${rec.public_requested ? "public comments" : "private notes"} from this reviewer over the next 6 hours are saved in D1 without extra e-mails to protect your inbox and Resend quota.
           </p>`
        : ""}
    </div>
  `;
}

// HTML confirmation page (no JS — either shows the outcome or a POST confirm form).
export function moderateHtmlPage({ title, message, accent = "#922038", form = null }) {
  const formHtml = form
    ? `<form method="POST" action="" style="margin-top:1.5em">
    <input type="hidden" name="id" value="${escapeHtml(form.id)}" />
    <input type="hidden" name="action" value="${escapeHtml(form.action)}" />
    <input type="hidden" name="t" value="${escapeHtml(form.t)}" />
    <button type="submit" style="background:${accent};color:#fff;border:0;border-radius:6px;padding:0.65em 1.25em;font-size:1rem;cursor:pointer">${escapeHtml(form.buttonLabel)}</button>
  </form>`
    : `<p class="hint">You can close this tab.</p>`;
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8" /><title>${escapeHtml(title)}</title>
<style>
  body{font-family:system-ui,sans-serif;max-width:560px;margin:6em auto;
       padding:0 1em;color:#1f1718;line-height:1.55}
  h1{font-size:1.4rem;color:${accent};margin-bottom:0.3em}
  p{color:#6f5d5a}
  .hint{font-size:0.85em;color:#80706a;margin-top:2em}
</style></head>
<body>
  <h1>${escapeHtml(title)}</h1>
  <p>${escapeHtml(message)}</p>
  ${formHtml}
</body></html>`;
}
