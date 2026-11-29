"""Embedded CSS stylesheet for ``gen_prompt_review.py``."""

from __future__ import annotations

REVIEW_CSS = """\
:root{--bg:#0f1115;--panel:#171a21;--line:#262b36;--ink:#dfe4ee;--mut:#7e8696;
--add:#16361f;--addbar:#2ea043;--del:#3a1c20;--delbar:#f85149;--acc:#6aa3ff;--gut:#11141a;}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:24px}
h1{font-size:22px;margin:0 0 4px}.sub{color:var(--mut);margin:0 0 18px}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 22px}
.chip{background:var(--panel);border:1px solid var(--line);border-radius:20px;padding:4px 12px;font-size:12px;color:var(--mut)}
.chip b{color:var(--ink)}
.nav{display:grid;gap:6px;margin:0 0 28px}
.navitem{display:grid;grid-template-columns:74px 1fr auto auto;gap:10px;align-items:center;text-decoration:none;
color:var(--ink);background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:8px 12px}
.navitem:hover{border-color:var(--acc)}.navitem .nm{font-family:ui-monospace,Menlo,monospace;font-size:12.5px}
.navitem .grp{color:var(--mut);font-size:11px}
.b{font-size:10.5px;text-transform:uppercase;letter-spacing:.04em;border-radius:5px;padding:2px 7px;font-weight:600;text-align:center}
.b.mod{background:#1f2a44;color:#8fb4ff}.b.new{background:#143226;color:#56d364}.b.del{background:#3a1d22;color:#ff9a9a}
.cnt{font-family:ui-monospace,monospace;font-size:12px;white-space:nowrap}.plus{color:var(--addbar)}.minus{color:var(--delbar)}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;margin:0 0 20px;overflow:hidden;scroll-margin-top:14px}
.card-h{display:flex;align-items:center;gap:12px;padding:12px 14px;border-bottom:1px solid var(--line);flex-wrap:wrap}
.path{font-family:ui-monospace,monospace;font-size:12.5px;flex:1;word-break:break-all}
.meta{color:var(--mut);font-size:11.5px;padding:8px 14px;border-bottom:1px solid var(--line)}
.meta .k{padding:0 5px;border-radius:3px}.meta .k.add{background:var(--add);color:#7ee2a8}.meta .k.del{background:var(--del);color:#ff9a9a}
.doc{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px}
.ln{display:grid;grid-template-columns:46px 1fr;border-left:3px solid transparent}
.ln .num{background:var(--gut);color:#4b5263;text-align:right;padding:1px 8px;user-select:none;font-size:11px}
.ln .tx{padding:1px 12px;white-space:pre-wrap;word-break:break-word}
.ln.ctx .tx{color:var(--ink)}
.ln.add{background:var(--add);border-left-color:var(--addbar)}.ln.add .tx{color:#c8f0d6}
.ln.del{background:var(--del);border-left-color:var(--delbar)}.ln.del .tx{color:#f0b3b6;text-decoration:line-through;text-decoration-color:#a04a4f}
.ln.del .num{color:var(--delbar)}
.kick{margin:0 0 30px}.kick h2{font-size:17px;margin:0 0 4px}
.sub2{color:var(--mut);font-size:12px;margin:0 0 14px;line-height:1.5}
.kgrid{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media(max-width:760px){.kgrid{grid-template-columns:1fr}}
.kcol{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px}
.kcol h3{margin:0 0 6px;font-size:14px}.kn{color:var(--mut);font-weight:400;font-size:11.5px}
.ksub{color:var(--mut);font-size:10.5px;text-transform:uppercase;letter-spacing:.05em;margin:12px 0 6px}
.catrow{display:flex;flex-wrap:wrap;gap:5px}
.catchip{background:#1b2230;border:1px solid var(--line);border-radius:5px;padding:2px 8px;font-family:ui-monospace,monospace;font-size:11px;color:#bcd0f0}
.catchip.mode{color:#cdb6f0}
.trow{padding:6px 0;border-top:1px solid var(--line)}
.tanc{font-size:11.5px;margin-bottom:2px}.tanc code{color:#8fb4ff}
.tterms{color:var(--ink);font-size:11.5px;line-height:1.45}
.kgrouphead{font-size:13px;font-weight:600;margin:18px 0 6px;display:flex;align-items:center;gap:8px}
.b.shared{background:#15303a;color:#5ad6e0}
.b.a1only{background:#3a2a14;color:#f0b85a}
.b.a2only{background:#2a1440;color:#c89bf0}
.b.gated{background:#20262f;color:#9aa3b2}
.srows{border-top:1px solid var(--line)}
.srows.a1{border-left:3px solid #b5762a;padding-left:10px}
.srow{display:grid;grid-template-columns:62px 1fr;gap:10px;align-items:start;padding:7px 2px;border-bottom:1px solid var(--line)}
.srow .sbody{min-width:0}
.qlabel{display:inline-block;font-size:9.5px;text-transform:uppercase;letter-spacing:.05em;color:var(--mut);background:#181c24;border:1px solid var(--line);border-radius:4px;padding:1px 6px;margin-right:6px}
.qand{color:#f0b85a;font-weight:600}
.hpwrap{margin-top:4px}
.hpat{font-family:ui-monospace,Menlo,monospace;font-size:10.5px;color:#9aa3b2;background:var(--gut);border-radius:4px;padding:2px 7px;margin:3px 0 0;word-break:break-all}
footer{color:var(--mut);font-size:12px;margin:28px 0 0;border-top:1px solid var(--line);padding-top:14px}a{color:var(--acc)}
.enums{margin:0 0 30px}.enums h2{font-size:17px;margin:0 0 4px}
.evgroup{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin:0 0 12px}
.evgroup h3{margin:0 0 8px;font-size:13px;color:var(--mut);text-transform:uppercase;letter-spacing:.05em}
.evrow{display:grid;grid-template-columns:280px 1fr;gap:12px;align-items:start;padding:7px 0;border-top:1px solid var(--line)}
.evrow:first-of-type{border-top:none}
@media(max-width:680px){.evrow{grid-template-columns:1fr}}
.evmeta code{font-family:ui-monospace,monospace;font-size:11.5px;color:#8fb4ff;display:block}
.evmeta .evname{color:var(--mut);font-size:10.5px}
.evchips{display:flex;flex-wrap:wrap;gap:5px}
.evchip{background:#1b2230;border:1px solid var(--line);border-radius:5px;padding:2px 8px;font-family:ui-monospace,monospace;font-size:11px;color:#cfd8ea;display:inline-flex;align-items:center;gap:6px}
.evchip.ev-homo{border-color:#2ea043;color:#7ee2a8}.evchip.ev-hetero{border-color:#6aa3ff;color:#a9c8ff}
.evaxis{font-size:9px;text-transform:uppercase;letter-spacing:.04em;border-radius:3px;padding:1px 4px;background:#0d1014;color:var(--mut)}
.ev-homo .evaxis{background:#143226;color:#56d364}.ev-hetero .evaxis{background:#142544;color:#8fb4ff}
.evaxis.ax-homo{background:#143226;color:#56d364}.evaxis.ax-hetero{background:#142544;color:#8fb4ff}
.determ{margin:0 0 30px}.determ h2{font-size:17px;margin:0 0 4px}
.dgrid{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media(max-width:760px){.dgrid{grid-template-columns:1fr}}
.dcard{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px}
.dhead{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:0 0 8px}
.dhead h3{margin:0;font-size:13px;color:var(--ink)}
.dbadge{font-size:10px;text-transform:uppercase;letter-spacing:.05em;border-radius:5px;padding:2px 7px;font-weight:600}
.d-full{background:#143226;color:#56d364;border:1px solid #2ea043}
.d-subset{background:#142544;color:#8fb4ff;border:1px solid #2a4a8a}
.d-none{background:#2a1d28;color:#cfd8ea;border:1px solid var(--line)}
.d-ids{background:#3a2e16;color:#f0c577;border:1px solid #6e5a2e}
.d-calibration-only{background:#2a1e44;color:#cdb6f0;border:1px solid #5a3e8a}
.flow{margin:0 0 30px}.flow h2{font-size:17px;margin:0 0 4px}
.fflow{display:flex;flex-direction:column;gap:8px}
.fcard{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px}
.fhead{display:flex;align-items:baseline;justify-content:space-between;gap:8px;margin:0 0 12px;flex-wrap:wrap}
.fhead h3{margin:0;font-size:13px;color:var(--ink)}
.factor{font-family:ui-monospace,monospace;font-size:11px;color:var(--mut)}
.fbody{display:grid;grid-template-columns:1fr 1.2fr 1fr;gap:14px}
@media(max-width:860px){.fbody{grid-template-columns:1fr}}
.fcol h4{margin:0 0 6px;font-size:10.5px;text-transform:uppercase;letter-spacing:.05em;color:var(--mut)}
.fcol ul{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:3px}
.fcol li{font-family:ui-monospace,monospace;font-size:11px;color:#cfd8ea;background:#0f1014;border-left:2px solid var(--line);padding:3px 8px;border-radius:0 4px 4px 0;line-height:1.45}
.fcol.fproc{font-family:inherit}
.fproctxt{font-size:12px;color:var(--ink);line-height:1.5}
.fproctxt code{font-family:ui-monospace,monospace;font-size:11px;color:#8fb4ff;background:#1b2230;border-radius:3px;padding:1px 4px}
.fproctxt strong{color:#56d364}
.farrow{text-align:center;font-size:18px;color:#5a3e8a;line-height:1}
.dprompts{display:flex;flex-wrap:wrap;gap:5px;margin:0 0 10px}
.dprompt{font-family:ui-monospace,Menlo,monospace;font-size:10.5px;background:#1b2230;border:1px solid var(--line);border-radius:4px;padding:2px 6px;color:#bcd0f0}
.dnote{color:var(--mut);font-size:11.5px;line-height:1.5;margin:0 0 10px;border-top:1px solid var(--line);padding-top:8px}
.dnote code{font-family:ui-monospace,monospace;font-size:11px;color:#8fb4ff}
.dnote strong{color:var(--ink)}.dnote em{color:var(--ink)}
.dfields{display:flex;flex-direction:column;gap:3px;border-top:1px solid var(--line);padding-top:8px}
.dfield{font-family:ui-monospace,monospace;font-size:11px;color:#c8f0d6;background:#0f1a14;border-left:2px solid var(--addbar);padding:3px 8px;border-radius:0 4px 4px 0;line-height:1.4}
.dnone{font-size:11.5px;color:var(--mut);border-top:1px solid var(--line);padding-top:8px}
.dnone code{font-family:ui-monospace,monospace;font-size:11px;color:#8fb4ff}
.pipe{margin:0 0 30px;scroll-margin-top:14px}.pipe h2{font-size:17px;margin:0 0 4px}
.pflow{display:flex;flex-direction:column;align-items:stretch;gap:6px}
.pstage{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px}
.pstage-h{font-size:13px;font-weight:600;color:var(--ink);display:flex;align-items:center;gap:8px;margin:0 0 6px}
.pstage-h code{font-family:ui-monospace,monospace;font-size:12px;color:#8fb4ff}
.pstage-b{color:var(--mut);font-size:11.5px;line-height:1.5}
.pstage-b code{font-family:ui-monospace,monospace;font-size:11px;color:#8fb4ff}
.pretrieval{border-color:#2a4a8a}
.pledgers{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0 0}
.pledger{display:flex;flex-direction:column;font-family:ui-monospace,monospace;font-size:12px;font-weight:600;border-radius:6px;padding:6px 10px}
.pledger .pln{font-weight:400;font-size:10px;text-transform:uppercase;letter-spacing:.04em;color:var(--mut);margin-top:2px}
.pledger-a1{background:#241a0c;border:1px solid #6e5320;color:#f0b85a}
.pledger-a2{background:#1f0f30;border:1px solid #5a3e8a;color:#c89bf0}
.parrow{text-align:center;font-size:12px;color:var(--mut);line-height:1.4;padding:2px 0}
.pbuilders{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media(max-width:760px){.pbuilders{grid-template-columns:1fr}}
.pbcol{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px;display:flex;flex-direction:column;gap:8px}
.pbcol-a1{border-left:3px solid #b5762a}
.pbcol-a2{border-left:3px solid #8a5fc8}
.pbcol-h{font-size:12px;font-weight:600;color:var(--ink);display:flex;align-items:center;gap:8px;margin:0 0 2px}
.pbcard{background:#0f1014;border:1px solid var(--line);border-radius:7px;padding:8px 10px}
.pbcard.pbrollup{background:#1a1228;border:1px solid #5a3e8a;border-left:3px solid #8a5fc8}
.pbname{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.pbname code{font-family:ui-monospace,monospace;font-size:11.5px;color:#cfd8ea}
.pbout{font-family:ui-monospace,monospace;font-size:11px;color:#7ee2a8;margin:3px 0 0}
.pbsub{font-size:10.5px;color:var(--mut);margin:2px 0 0;line-height:1.45}
.pbtag{font-size:9px;text-transform:uppercase;letter-spacing:.04em;border-radius:4px;padding:1px 6px;font-weight:600}
.pbtag-a1{background:#3a2a14;color:#f0b85a}
.pbtag-a2{background:#2a1440;color:#c89bf0}
.pbtag-rollup{background:#241a3a;color:#b58af0;border:1px solid #5a3e8a}
.pbtag-shared{background:#15303a;color:#5ad6e0;border:1px solid #2a6a78}
.pbcol-shared{border-left:3px solid #2a6a78}
.psynth{border-color:#5a3e8a}
.psynth-out{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 0}
.poutchip{font-family:ui-monospace,monospace;font-size:11px;color:#a9c8ff;background:#142544;border:1px solid #2a4a8a;border-radius:5px;padding:2px 8px}
.poutchip-frozen{color:#5ad6e0;background:#15303a;border-color:#2a6a78}
.precord{align-self:center;background:#143226;border:1px solid #2ea043;border-radius:8px;padding:8px 16px}
.precord code{font-family:ui-monospace,monospace;font-size:13px;font-weight:600;color:#7ee2a8}
"""
