import test from "node:test";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import {
  handleFeedbackDelete,
  handleFeedbackEdit,
  handleFeedbackModerate,
  handleFeedbackModeratePost,
  handleFeedbackPublic,
  handleFeedbackSubmit,
} from "../src/routes/feedback.js";

function makeD1(sqlite) {
  return {
    prepare(sql) {
      return {
        bind(...args) {
          return {
            first: async () => sqlite.prepare(sql).get(...args) ?? null,
            all: async () => ({ results: sqlite.prepare(sql).all(...args) }),
            run: async () => sqlite.prepare(sql).run(...args),
          };
        },
        first: async () => sqlite.prepare(sql).get() ?? null,
        all: async () => ({ results: sqlite.prepare(sql).all() }),
        run: async () => sqlite.prepare(sql).run(),
      };
    },
  };
}

function makeFixture({ legacy = false } = {}) {
  const priv = new DatabaseSync(":memory:");
  const pub = new DatabaseSync(":memory:");
  const threadCols = legacy
    ? ""
    : ", section_id TEXT, section_title TEXT, parent_id TEXT, quote_exact TEXT, quote_prefix TEXT, quote_suffix TEXT";
  priv.exec(`
    CREATE TABLE feedback (
      id TEXT PRIMARY KEY,
      gene_symbol TEXT NOT NULL,
      uniprot_acc TEXT,
      submitter_name TEXT NOT NULL,
      submitter_email TEXT NOT NULL,
      subject TEXT NOT NULL,
      comment TEXT NOT NULL,
      public_requested INTEGER NOT NULL DEFAULT 0,
      status TEXT NOT NULL DEFAULT 'pending',
      referrer TEXT,
      user_agent TEXT,
      site_version TEXT,
      ip_hash TEXT,
      approve_token TEXT NOT NULL,
      created_at TEXT NOT NULL DEFAULT (datetime('now')),
      moderated_at TEXT
      ${threadCols}
    );
  `);
  pub.exec(`
    CREATE TABLE feedback_public (
      id TEXT PRIMARY KEY,
      gene_symbol TEXT NOT NULL,
      submitter_name TEXT NOT NULL,
      comment TEXT NOT NULL,
      approved_at TEXT NOT NULL DEFAULT (datetime('now'))
      ${threadCols}
    );
  `);
  const kv = new Map();
  const FEEDBACK_RATELIMIT = {
    get: async (k) => kv.get(k) ?? null,
    put: async (k, v) => { kv.set(k, v); },
  };
  const emails = [];
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    const s = String(url);
    if (s.includes("turnstile/v0/siteverify")) {
      return new Response(JSON.stringify({ success: true }), { status: 200 });
    }
    if (s.includes("api.resend.com/emails")) {
      emails.push(JSON.parse(init.body));
      return new Response(JSON.stringify({ id: "mail-1" }), { status: 200 });
    }
    return origFetch(url, init);
  };
  const env = {
    FEEDBACK_DB: makeD1(priv),
    DB: makeD1(pub),
    FEEDBACK_RATELIMIT,
    TURNSTILE_SECRET_KEY: "test-secret",
    MAGIC_LINK_SECRET: "magic-secret",
    RESEND_API_KEY: "resend-key",
    MAINTAINER_EMAIL: "becca@deliverome.org",
  };
  const cleanup = () => { globalThis.fetch = origFetch; };
  return { env, priv, pub, emails, cleanup };
}

test("BRIEF-* public comments publish live immediately, support threaded replies, edit/delete, and admin takedown", async () => {
  const { env, emails, cleanup } = makeFixture();
  try {
    const base = "https://api.deliverome.org/surfaceome";
    // 1. Submit public highlight-anchored comment with NO email -> auto-publishes immediately.
    const r1 = await handleFeedbackSubmit(
      new Request(`${base}/v1/feedback/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "CF-Connecting-IP": "1.2.3.4" },
        body: JSON.stringify({
          gene: "BRIEF-V1-LIBRARY",
          name: "Reviewer A",
          email: "",
          subject: "v1 Brief — Open decisions",
          comment: "Consider EF1a vs EFS in primary T cells too.",
          section_id: "decisions",
          section_title: "Decisions we would like reviewers to weigh in on",
          quote_exact: "EF1α gives ~1.5–2.4× brighter SpyCatcher signal",
          quote_prefix: "our default ",
          quote_suffix: " and more Spy+ cells",
          public_requested: true,
          turnstile_token: "ok",
        }),
      }),
      env,
      new URL(`${base}/v1/feedback/submit`),
    );
    assert.equal(r1.status, 200);
    const { id: parentId, edit_token: parentEditToken, published } = await r1.json();
    assert.equal(published, true);
    assert.ok(parentEditToken, "expected edit_token for author self-service");
    assert.equal(emails.length, 1);
    assert.equal(emails[0].reply_to, undefined);
    assert.match(emails[0].html, /Remove from page/);
    assert.match(emails[0].html, /brighter SpyCatcher signal/);

    // 2. Private comment NEVER publishes publicly.
    const rPriv = await handleFeedbackSubmit(
      new Request(`${base}/v1/feedback/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "CF-Connecting-IP": "1.2.3.5" },
        body: JSON.stringify({
          gene: "BRIEF-V1-LIBRARY",
          name: "Private Reviewer",
          subject: "Private note",
          comment: "Internal observation only.",
          public_requested: false,
          turnstile_token: "ok",
        }),
      }),
      env,
      new URL(`${base}/v1/feedback/submit`),
    );
    assert.equal(rPriv.status, 200);
    assert.equal((await rPriv.json()).published, false);
    assert.match(emails[1].html, /Private \(Deliverome team only/);

    // 3. Another reviewer replies immediately (no approval wait!) and inherits section_id.
    const rReply = await handleFeedbackSubmit(
      new Request(`${base}/v1/feedback/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "CF-Connecting-IP": "1.2.3.6" },
        body: JSON.stringify({
          gene: "BRIEF-V1-LIBRARY",
          name: "Reviewer B",
          subject: "Reply to Reviewer A",
          comment: "Great point — we are testing primary cells next sprint!",
          parent_id: parentId,
          public_requested: true,
          turnstile_token: "ok",
        }),
      }),
      env,
      new URL(`${base}/v1/feedback/submit`),
    );
    assert.equal(rReply.status, 200);
    const { id: replyId, edit_token: replyEditToken } = await rReply.json();
    assert.match(emails[2].html, /Replying to Reviewer A/);

    // 4. Author edits their own comment with edit_token; wrong token is rejected 403.
    const badEdit = await handleFeedbackEdit(
      new Request(`${base}/v1/feedback/edit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: parentId, edit_token: "forged", comment: "Hacked" }),
      }),
      env,
    );
    assert.equal(badEdit.status, 403);

    const okEdit = await handleFeedbackEdit(
      new Request(`${base}/v1/feedback/edit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          id: parentId,
          edit_token: parentEditToken,
          comment: "Edited: consider EF1a vs EFS in primary T and NK cells.",
        }),
      }),
      env,
    );
    assert.equal(okEdit.status, 200);

    // 5. Public endpoint returns edited parent + live reply with no-cache, never the private note.
    const pubRes = await handleFeedbackPublic(env, new URL(`${base}/v1/feedback/public?gene=BRIEF-V1-LIBRARY`));
    assert.equal(pubRes.status, 200);
    assert.match(pubRes.headers.get("Cache-Control") || "", /max-age=0/);
    const data = await pubRes.json();
    assert.equal(data.notes.length, 2);
    assert.equal(data.notes[0].comment, "Edited: consider EF1a vs EFS in primary T and NK cells.");
    assert.equal(data.notes[0].quote_exact, "EF1α gives ~1.5–2.4× brighter SpyCatcher signal");
    assert.equal(data.notes[1].parent_id, parentId);
    assert.equal(data.notes[1].section_id, "decisions");

    // 6. Author deletes their reply with edit_token.
    const okDel = await handleFeedbackDelete(
      new Request(`${base}/v1/feedback/delete`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: replyId, edit_token: replyEditToken }),
      }),
      env,
    );
    assert.equal(okDel.status, 200);
    const afterDel = await (await handleFeedbackPublic(env, new URL(`${base}/v1/feedback/public?gene=BRIEF-V1-LIBRARY`))).json();
    assert.equal(afterDel.notes.length, 1);

    // 7. Maintainer post-moderation takedown ("Remove from page") removes parent from feedback_public.
    const discardMatch = emails[0].html.match(/href="([^"]*action=discard[^"]*)"/);
    assert.ok(discardMatch, "expected Remove from page link in email");
    const discardUrl = new URL(discardMatch[1].replace(/&amp;/g, "&"));
    const confirmDiscard = await handleFeedbackModerate(env, discardUrl);
    assert.equal(confirmDiscard.status, 200);
    const postDiscard = await handleFeedbackModeratePost(
      new Request(discardUrl, { method: "POST" }),
      env,
      discardUrl,
    );
    assert.equal(postDiscard.status, 200);
    const afterTakedown = await (await handleFeedbackPublic(env, new URL(`${base}/v1/feedback/public?gene=BRIEF-V1-LIBRARY`))).json();
    assert.equal(afterTakedown.notes.length, 0);
  } finally {
    cleanup();
  }
});

test("gene pages still require pre-moderation before appearing publicly", async () => {
  const { env, emails, cleanup } = makeFixture();
  try {
    const base = "https://api.deliverome.org/surfaceome";
    const r = await handleFeedbackSubmit(
      new Request(`${base}/v1/feedback/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "CF-Connecting-IP": "5.5.5.5" },
        body: JSON.stringify({
          gene: "EGFR",
          name: "Gene Reviewer",
          email: "r@example.com",
          subject: "EGFR note",
          comment: "Needs approval first.",
          public_requested: true,
          turnstile_token: "ok",
        }),
      }),
      env,
      new URL(`${base}/v1/feedback/submit`),
    );
    assert.equal(r.status, 200);
    assert.equal((await r.json()).published, false);
    const before = await (await handleFeedbackPublic(env, new URL(`${base}/v1/feedback/public?gene=EGFR`))).json();
    assert.equal(before.notes.length, 0);

    const approveUrl = new URL(
      emails[0].html.match(/href="([^"]*action=public[^"]*)"/)[1].replace(/&amp;/g, "&"),
    );
    await handleFeedbackModeratePost(new Request(approveUrl, { method: "POST" }), env, approveUrl);
    const after = await (await handleFeedbackPublic(env, new URL(`${base}/v1/feedback/public?gene=EGFR`))).json();
    assert.equal(after.notes.length, 1);
  } finally {
    cleanup();
  }
});

test("gracefully degrades on legacy un-migrated D1 schema", async () => {
  const { env, cleanup } = makeFixture({ legacy: true });
  try {
    const base = "https://api.deliverome.org/surfaceome";
    const r = await handleFeedbackSubmit(
      new Request(`${base}/v1/feedback/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "CF-Connecting-IP": "9.9.9.9" },
        body: JSON.stringify({
          gene: "BRIEF-V1-LIBRARY",
          name: "Legacy Tester",
          subject: "Legacy check",
          comment: "Still works before migration runs.",
          section_id: "decisions",
          public_requested: true,
          turnstile_token: "ok",
        }),
      }),
      env,
      new URL(`${base}/v1/feedback/submit`),
    );
    assert.equal(r.status, 200);
    const pubRes = await handleFeedbackPublic(env, new URL(`${base}/v1/feedback/public?gene=BRIEF-V1-LIBRARY`));
    const data = await pubRes.json();
    assert.equal(data.notes.length, 1);
    assert.equal(data.notes[0].submitter_name, "Legacy Tester");
  } finally {
    cleanup();
  }
});

test("BRIEF-* session_token lets verified browsers skip Turnstile on subsequent comments and rejects forged/expired tokens", async () => {
  const { env, cleanup } = makeFixture();
  let turnstileCalls = 0;
  const wrappedFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    if (String(url).includes("turnstile/v0/siteverify")) turnstileCalls += 1;
    return wrappedFetch(url, init);
  };
  try {
    const base = "https://api.deliverome.org/surfaceome";
    // 1. First comment verifies Turnstile and returns a 24h session_token.
    const r1 = await handleFeedbackSubmit(
      new Request(`${base}/v1/feedback/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "CF-Connecting-IP": "2.2.2.2" },
        body: JSON.stringify({
          gene: "BRIEF-V1-LIBRARY",
          name: "Reviewer A",
          subject: "First comment",
          comment: "Initial review note.",
          public_requested: true,
          turnstile_token: "ok",
        }),
      }),
      env,
      new URL(`${base}/v1/feedback/submit`),
    );
    assert.equal(r1.status, 200);
    const j1 = await r1.json();
    assert.ok(j1.session_token, "expected signed session_token");
    assert.ok(j1.session_expires_at > Date.now());
    assert.equal(turnstileCalls, 1);

    // 2. Second comment uses session_token with NO turnstile_token -> zero siteverify calls!
    const r2 = await handleFeedbackSubmit(
      new Request(`${base}/v1/feedback/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "CF-Connecting-IP": "2.2.2.2" },
        body: JSON.stringify({
          gene: "BRIEF-V1-LIBRARY",
          name: "Reviewer A",
          subject: "Second comment",
          comment: "Follow-up note without Turnstile.",
          public_requested: true,
          session_token: j1.session_token,
        }),
      }),
      env,
      new URL(`${base}/v1/feedback/submit`),
    );
    assert.equal(r2.status, 200);
    assert.equal(turnstileCalls, 1, "should not call siteverify when session_token is valid");

    // 3. Forged session_token without Turnstile is rejected 400 turnstile_failed.
    const rBad = await handleFeedbackSubmit(
      new Request(`${base}/v1/feedback/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "CF-Connecting-IP": "2.2.2.2" },
        body: JSON.stringify({
          gene: "BRIEF-V1-LIBRARY",
          name: "Reviewer A",
          subject: "Forged",
          comment: "Should fail.",
          public_requested: true,
          session_token: "9999999999.forged",
        }),
      }),
      env,
      new URL(`${base}/v1/feedback/submit`),
    );
    assert.equal(rBad.status, 400);
  } finally {
    cleanup();
  }
});

test("deleting a root comment with replies tombstones it in place and cleans up once last reply is deleted", async () => {
  const { env, cleanup } = makeFixture();
  try {
    const base = "https://api.deliverome.org/surfaceome";
    const rRoot = await handleFeedbackSubmit(
      new Request(`${base}/v1/feedback/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "CF-Connecting-IP": "3.3.3.3" },
        body: JSON.stringify({
          gene: "BRIEF-V1-LIBRARY",
          name: "Reviewer A",
          subject: "Root",
          comment: "Root comment with anchor.",
          section_id: "decisions",
          quote_exact: "anchored text",
          public_requested: true,
          turnstile_token: "ok",
        }),
      }),
      env,
      new URL(`${base}/v1/feedback/submit`),
    );
    const { id: rootId, edit_token: rootEdit, session_token: sess } = await rRoot.json();

    const rReply = await handleFeedbackSubmit(
      new Request(`${base}/v1/feedback/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "CF-Connecting-IP": "3.3.3.4" },
        body: JSON.stringify({
          gene: "BRIEF-V1-LIBRARY",
          name: "Reviewer B",
          subject: "Reply",
          comment: "Important reply that should remain anchored.",
          parent_id: rootId,
          public_requested: true,
          session_token: sess,
        }),
      }),
      env,
      new URL(`${base}/v1/feedback/submit`),
    );
    const { id: replyId, edit_token: replyEdit } = await rReply.json();

    // Delete root while reply exists -> tombstoned in place, quote & reply preserved!
    const dRoot = await handleFeedbackDelete(
      new Request(`${base}/v1/feedback/delete`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: rootId, edit_token: rootEdit }),
      }),
      env,
    );
    const dRootJson = await dRoot.json();
    assert.equal(dRoot.status, 200);
    assert.equal(dRootJson.tombstoned, true);

    const mid = await (await handleFeedbackPublic(env, new URL(`${base}/v1/feedback/public?gene=BRIEF-V1-LIBRARY`))).json();
    assert.equal(mid.notes.length, 2);
    assert.equal(mid.notes[0].submitter_name, "[deleted]");
    assert.equal(mid.notes[0].quote_exact, "anchored text");
    assert.equal(mid.notes[1].parent_id, rootId);

    // Delete the final reply -> both reply and empty parent tombstone are removed!
    const dReply = await handleFeedbackDelete(
      new Request(`${base}/v1/feedback/delete`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: replyId, edit_token: replyEdit }),
      }),
      env,
    );
    const dReplyJson = await dReply.json();
    assert.equal(dReply.status, 200);
    assert.equal(dReplyJson.tombstoned, false);
    assert.equal(dReplyJson.parent_cleaned, rootId);

    const after = await (await handleFeedbackPublic(env, new URL(`${base}/v1/feedback/public?gene=BRIEF-V1-LIBRARY`))).json();
    assert.equal(after.notes.length, 0);
  } finally {
    cleanup();
  }
});

test("BRIEF-* Resend emails coalesce bursts to 1 per reviewer per 6h while still alerting for private notes and distinct colleagues", async () => {
  const { env, emails, cleanup } = makeFixture();
  try {
    const base = "https://api.deliverome.org/surfaceome";
    const post = (payload, ip = "4.4.4.4") =>
      handleFeedbackSubmit(
        new Request(`${base}/v1/feedback/submit`, {
          method: "POST",
          headers: { "Content-Type": "application/json", "CF-Connecting-IP": ip },
          body: JSON.stringify({
            gene: "BRIEF-V1-LIBRARY",
            subject: "Burst note",
            turnstile_token: "ok",
            ...payload,
          }),
        }),
        env,
        new URL(`${base}/v1/feedback/submit`),
      );

    // Same reviewer posts 3 public comments in a burst -> all 3 publish, only 1 email sent.
    const r1 = await post({ name: "Reviewer A", comment: "Note 1", public_requested: true });
    const { session_token: sess } = await r1.json();
    await post({ name: "Reviewer A", comment: "Note 2", public_requested: true, session_token: sess });
    await post({ name: "Reviewer A", comment: "Note 3", public_requested: true, session_token: sess });
    assert.equal(emails.length, 1);

    const pub = await (await handleFeedbackPublic(env, new URL(`${base}/v1/feedback/public?gene=BRIEF-V1-LIBRARY`))).json();
    assert.equal(pub.notes.length, 3);

    // Same reviewer sends 2 private notes -> first private note sends 1 email, second is quieted.
    await post({ name: "Reviewer A", comment: "Private 1", public_requested: false, session_token: sess });
    await post({ name: "Reviewer A", comment: "Private 2", public_requested: false, session_token: sess });
    assert.equal(emails.length, 2);

    // Distinct colleague on the same office NAT IP still gets their own 1 alert.
    await post({ name: "Reviewer B", comment: "Colleague note", public_requested: true });
    assert.equal(emails.length, 3);
  } finally {
    cleanup();
  }
});
