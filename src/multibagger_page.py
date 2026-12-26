"""Renders docs/multibagger.html: the Early multibaggers tab."""
import json

from .config import DOCS
from .setups_page import TEMPLATE as _SETUPS


def render(payload):
    DOCS.mkdir(parents=True, exist_ok=True)
    p = dict(payload)
    (DOCS / "multibagger_feed.json").write_text(json.dumps(p.pop("feed", []), separators=(",", ":"), allow_nan=False, default=str), encoding="utf-8")
    blob = json.dumps(p, separators=(",", ":"), allow_nan=False, default=str).replace("</", "<\\/")
    head = _SETUPS[:_SETUPS.index("</style>")].replace("<title>Trade setups: monthly, weekly, daily</title>", "<title>Early multibaggers</title>")
    (DOCS / "multibagger.html").write_text(head + TEMPLATE.replace("__DATA__", blob), encoding="utf-8")


TEMPLATE = r"""
.tb{font:600 .85rem var(--font);border:1px solid var(--line);background:var(--panel);color:var(--ink);border-radius:999px;padding:6px 14px;cursor:pointer}
.tb[aria-pressed="true"]{background:var(--ink);color:var(--panel);border-color:var(--ink)}
.row{border:1px solid var(--line);border-radius:12px;margin:0 0 10px;background:var(--panel)}
.row>summary{list-style:none;cursor:pointer;padding:12px 14px}
.row>summary::-webkit-details-marker{display:none}
.row>summary:focus-visible{outline:2px solid var(--focus);outline-offset:2px;border-radius:12px}
.top{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:baseline}
.top .nm{color:var(--muted);font-size:.84rem;flex:1 1 160px;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.top .sg{font-size:.82rem;color:var(--muted);white-space:nowrap}.top .sg b{color:var(--ink)}
.kv{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px 16px;margin:10px 0 0;font-size:.95rem}
@media(min-width:700px){.kv{grid-template-columns:repeat(4,minmax(0,1fr))}}
.kv div>span:first-child{display:block;color:var(--muted);font-size:.76rem}.kv b{font-weight:600}
.chg{margin:10px 0 0;font-size:.9rem;max-width:90ch}
.chg .k{font-weight:600}
.body{border-top:1px solid var(--line);padding:4px 14px 14px;font-size:.88rem}
.body h3{font-size:.92rem;margin:14px 0 4px}
.body p{margin:0 0 6px;max-width:85ch}
.body ul{list-style:none;margin:0;padding:0}.body li{padding:5px 0;max-width:90ch}
.sgn{display:grid;gap:2px 20px}@media(min-width:760px){.sgn{grid-template-columns:repeat(2,minmax(0,1fr))}}
.when{color:var(--muted);font-size:.8rem}
.body a,.fd a,.note a{color:var(--focus)}
.fd{list-style:none;margin:0;padding:0}.fd li{padding:10px 0;border-top:1px solid var(--line);font-size:.88rem}
.fd p{margin:3px 0 0;max-width:95ch;overflow-wrap:anywhere}
.res td,.res th{white-space:normal}
.hide{display:none}
</style>
</head>
<body>
<div class="wrap">
<header>
  <h1>Early multibaggers</h1>
  <div id="gsearch"></div>
  <nav aria-label="Dashboards"><a href="index.html">Sector rotation</a><a href="tam.html">TAM screener</a><a href="multibagger.html" aria-current="page">Early multibaggers</a></nav>
</header>
<p class="stamp" id="gen"></p>
<section class="panel" id="warn" hidden></section>
<section class="panel">
  <h2>Companies whose business is getting better</h2>
  <p class="sub">The pattern is Neuland Labs in 2023: operating margin up from 15% to 23%, sales growing, little debt, still a fair price. Every NSE stock is checked. This is a list to study, not a list to buy: in past years more than half of the matches lost money (see the test below).</p>
  <div class="tools" role="group" aria-label="Which companies to show" id="flt"></div>
  <div class="tools"><input type="search" id="q" placeholder="Find a stock" aria-label="Find a stock"><label class="tog">Sort by <select id="so"><option value="d">Best fit first</option><option value="new">Newest on the list</option><option value="pe">Lowest P/E</option><option value="dm">Biggest margin rise</option><option value="g">Fastest sales growth</option><option value="mc">Smallest company</option></select></label></div>
  <p class="sub" id="hint"></p>
  <div id="rows"></div>
  <button class="more" id="more" hidden>Show more</button>
</section>
<section class="panel">
  <h2>What is changing across all NSE companies</h2>
  <p class="sub">New plants, products, long contracts, approvals, business deals and orders worth 10% or more of a year's sales, taken from company filings on NSE. New ones appear by themselves.</p>
  <div class="tools"><label class="tog">Show <select id="fk"></select></label><label class="tog"><select id="fs" aria-label="Which companies"><option value="">All companies</option><option value="up">Margin and sales also rising</option><option value="c">On the list above</option><option value="s">Small companies (under ₹10,000 crore)</option></select></label><input type="search" id="fq" placeholder="Find a stock or word" aria-label="Find a stock or word"></div>
  <p class="sub" id="fn"></p>
  <ul class="fd" id="feed"></ul>
  <button class="more" id="fmore" hidden>Show more</button>
</section>
<section class="panel" id="gonep" hidden><h2>Dropped off the list</h2><p class="sub">Price change is from the day it joined the list to now.</p><div class="tbl" id="gone"></div></section>
<section class="panel">
  <h2>Would this have worked before?</h2>
  <p class="sub">The same number rules (without the latest-quarter check), applied to results for the year to March and bought at the start of July. Typical means the middle stock. Prices run to 24 December 2026.</p>
  <div class="tbl"><table class="res"><thead><tr><th class="l">Bought</th><th>Stocks that passed</th><th>Typical result</th><th>Doubled</th><th>Lost money</th><th>Typical small stock</th><th>NIFTY 50</th></tr></thead><tbody>
    <tr><td>July 2024</td><td>15</td><td class="bad">-22%</td><td>2</td><td>9</td><td class="bad">-27%</td><td>+4%</td></tr>
    <tr><td>July 2025</td><td>23</td><td class="bad">-13%</td><td>0</td><td>14</td><td class="bad">-19%</td><td>+1%</td></tr></tbody></table></div>
  <ul class="note" style="padding-left:18px;margin:10px 0 0">
    <li>Neuland itself passed in July 2023 at about ₹3,080 and again in July 2024. It is up about 7.7 times since the first date.</li>
    <li>The rules missed most big winners: small stocks rose 3 times or more 36 times after these two dates, and only one of those, Neuland, was on the list.</li>
    <li>The rules were written after looking at Neuland, these were weak years for small stocks, and stocks since removed from NSE are missing from the test. Earlier years could not be tested for all stocks.</li>
    <li>Not tested: the seven signs, and the business changes read from filings.</li></ul>
</section>
<section class="panel">
  <h2>How it works</h2>
  <ul class="note" style="padding-left:18px;margin:0">
    <li id="rule"></li>
    <li><b>Numbers</b> come from quarterly results on Yahoo Finance and refresh by themselves. Margin means operating profit as a share of sales over the last four quarters, compared with the full year before.</li>
    <li><b>What is changing</b> is picked from NSE filings and the latest earnings call by searching for key words. It can miss things or pick a poor sentence, so open the source before relying on it.</li>
    <li><b>Claude's notes</b> were written by hand on the date shown. They do not update by themselves.</li>
    <li><b>Sudden jump</b> means margin and sales leapt in the last two quarters. That is often a price spike in chemicals or oil, not a better business.</li></ul>
  <p class="note">For information only, not investment advice.</p>
</section>
</div>
<script>
const D = __DATA__;
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmt = (v, d=0) => v==null ? "–" : Number(v).toLocaleString("en-IN",{minimumFractionDigits:d,maximumFractionDigits:d});
const pc = (v, d=0) => v==null ? "–" : `<span class="${v>=0?'ok':'bad'}">${v>0?"+":""}${fmt(v,d)}%</span>`;
const dt = s => s ? new Date(s.slice(0,10)+"T00:00:00").toLocaleDateString("en-IN",{day:"numeric",month:"short",year:"numeric"}) : "–";
const my = s => s ? new Date(s.slice(0,7)+"-01T00:00:00").toLocaleDateString("en-IN",{month:"short",year:"numeric"}) : "–";
const link = (u, t) => /^https:\/\//i.test(u||"") ? `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(t)}</a>` : "";
const ST = {high:["New high margin","var(--up)"], rec:["Recovering to an old level","var(--focus)"], jump:["Sudden jump","var(--warn)"]};
const FIT = {close:"Close to the Neuland pattern", partly:"Partly fits", cycle:"Looks like a price cycle"};
const KC = {cap:"#2F62C8",prod:"#6B4BB8",cont:"#13857A",appr:"#1E8F5A",deal:"#5B6472",ord:"#13857A",bad:"#C2453B"};
const kind = k => `<span class="chip" style="--c:${KC[k]||'#5B6472'}">${esc(D.kinds[k]||k)}</span>`;
const days = s => s ? Math.round((new Date(D.today) - new Date(s))/864e5) : 1e6;
document.getElementById("gen").textContent = D.demo ? "Demo data has no company filings, so this page is empty." :
  `Updated ${D.generated}. ${fmt(D.checked)} of ${fmt(D.listed)} NSE stocks have enough results to check. Results read on ${dt(D.res_at)}, filings up to ${dt(D.fil_at)}.`;
(function(){ const w = [], el = document.getElementById("warn");
  if (D.res_at && days(D.res_at) > 7) w.push(`The results have not refreshed since ${dt(D.res_at)}${D.res_fail?", because Yahoo refused the last request":""}. Prices are current, but margins and sales are from that date.`);
  if (D.fil_at && days(D.fil_at) > 3) w.push(`NSE filings have not refreshed since ${dt(D.fil_at)}.`);
  if (w.length){ el.hidden = false; el.innerHTML = w.map(x=>`<p style="margin:0">${esc(x)}</p>`).join(""); el.style.borderLeft = "5px solid var(--warn)"; } })();
if (D.rule) document.getElementById("rule").innerHTML = `<b>To pass:</b> margin up ${D.rule.margin_up} points or more and now between ${D.rule.margin[0]}% and ${D.rule.margin[1]}%, sales growing ${D.rule.growth}% or more a year, P/E ${D.rule.max_pe} or less, debt below equity, cash coming in over two years, latest quarter's margin no worse than a year ago, value ₹${fmt(D.rule.min_mcap)} to ₹${fmt(D.rule.max_mcap)} crore, and at least ₹${D.rule.min_turn} crore traded a day. Banks and finance companies are left out.`;

// ---------- the list ----------
const F = [["fit","Passed, steady",r=>r.ok && r.st!=="jump"],["jump","Passed, sudden jump",r=>r.ok && r.st==="jump"],["note","With Claude's notes",r=>r.note],["dear","Too pricey for now",r=>!r.ok && r.dear && !r.big],["big","Larger companies",r=>r.big]];
let cur = "fit", shown = 15;
const signs = r => `<span class="sg"><b>${r.sc} of 7</b> signs</span>`;
function lead(r){            // the one-line answer to "what is changing"
  if (r.note) return `<span class="k">${esc(FIT[r.note.fit]||"Note")}.</span> ${esc(r.note.t.split(/(?<=\.)\s/)[0])} ${esc(r.note.t.split(/(?<=\.)\s/)[1]||"")}`;
  const g = r.ch.find(c=>!c.vague && c.k!=="deal") || r.ch.find(c=>!c.vague);
  const q = r.call && r.call.x.length ? r.call.x[0] : null;
  if (g) return `${kind(g.k)} ${esc(g.t.length>230 ? g.t.slice(0,230)+"…" : g.t)} <span class="when">${dt(g.d)}</span>`;
  if (q) return `<span class="k">From the earnings call:</span> “${esc(q[1].length>230 ? q[1].slice(0,230)+"…" : q[1])}” <span class="when">${dt(r.call.d)}</span>`;
  return `<span class="mut">The numbers are improving, but no clear reason was found in its filings yet.</span>`;
}
function body(r){
  const n = r.note, c = r.call;
  const caps = [r.plant2!=null?`Factories and equipment ${r.plant2>=0?"up":"down"} ${fmt(Math.abs(r.plant2))}% in two years`:"", r.wip?`${fmt(r.wip)}% more under construction`:""].filter(Boolean).join(", ");
  return `<div class="body">
  ${n?`<h3>What is changing: Claude's note</h3><p>${esc(n.t)}</p><p><b>What could go wrong:</b> ${esc(n.r)}</p><p class="when">Written ${dt(n.d)} from the company's earnings call. ${link(n.u,"Open the call")}</p>`:""}
  ${c?`<h3>In the company's own words</h3><ul>${c.x.map(([k,v])=>`<li><b>${esc(k)}:</b> “${esc(v)}”</li>`).join("")}</ul><p class="when">Picked automatically from the call filed ${dt(c.d)}. ${link(c.u,"Open the call")}</p>`:""}
  ${r.ch.length?`<h3>Business changes filed with NSE</h3><ul>${r.ch.map(x=>`<li>${kind(x.k)} ${x.vague?'<span class="mut">Filed without a readable summary.</span>':esc(x.t)} <span class="when">${dt(x.d)}</span> ${link(x.u,"Filing")}</li>`).join("")}</ul>`:""}
  <h3>The seven signs</h3><ul class="sgn">${r.signs.map(([t,v])=>`<li style="padding:2px 0"><b class="${v?'ok':'mut'}">${v?"Yes":"No"}</b> · ${esc(t)}</li>`).join("")}</ul>
  <h3>Results</h3><div class="tbl"><table><thead><tr><th class="l">Year to</th>${r.hist.map(h=>`<th>${my(h[0])}</th>`).join("")}<th>Last 4 quarters</th></tr></thead><tbody>
    <tr><td>Sales (₹ crore)</td>${r.hist.map(h=>`<td>${fmt(h[2])}</td>`).join("")}<td><b>${fmt(r.sales)}</b></td></tr><tr><td>Operating margin</td>${r.hist.map(h=>`<td>${fmt(h[1],1)}%</td>`).join("")}<td><b>${fmt(r.m1,1)}%</b></td></tr></tbody></table></div>
  <div class="tbl" style="margin-top:8px"><table><thead><tr><th class="l">Quarter to</th>${r.qh.map(h=>`<th>${my(h[0])}</th>`).join("")}</tr></thead><tbody>
    <tr><td>Sales (₹ crore)</td>${r.qh.map(h=>`<td>${fmt(h[2])}</td>`).join("")}</tr><tr><td>Operating margin</td>${r.qh.map(h=>`<td>${h[1]==null?"–":fmt(h[1],1)+"%"}</td>`).join("")}</tr></tbody></table></div>
  <p style="margin-top:10px">${[caps, `Debt is ${fmt(r.de,2)} times equity`, r.sq!=null?`Latest quarter's sales ${r.sq>=0?"up":"down"} ${fmt(Math.abs(r.sq))}% on a year ago`:""].filter(Boolean).join(". ")}.</p>
  ${r.one?`<p class="mid">More than half of the last year's profit came in one quarter, so the P/E may look lower than it really is.</p>`:""}
  ${r.asm||r.plg?`<p class="bad">${[r.asm?`On NSE's additional surveillance list (${esc(r.asm)})`:"", r.plg?`promoters have pledged ${fmt(r.plg)}% of their shares`:""].filter(Boolean).join("; ")}.</p>`:""}
  <p>${link("https://www.screener.in/company/"+encodeURIComponent(r.s)+"/","Screener.in")} · ${link("https://www.tradingview.com/chart/?symbol="+encodeURIComponent("NSE:"+r.s.replace(/[&-]/g,"_"))+"&interval=W","Weekly chart")}</p></div>`;
}
function rows(){
  const f = F.find(x=>x[0]===cur), q = document.getElementById("q").value.trim().toLowerCase(), so = document.getElementById("so").value;
  let L = D.rows.filter(r => q ? (r.s+" "+r.n).toLowerCase().includes(q) : f[2](r));
  const K = {pe:r=>r.pe??1e9, dm:r=>-(r.m1-r.m0), g:r=>-r.g, mc:r=>r.mc, new:r=>days(r.since)}[so];
  if (K) L = [...L].sort((a,b)=>K(a)-K(b));
  else L = [...L].sort((a,b)=>({close:0,partly:1}[a.note?.fit]??2)-({close:0,partly:1}[b.note?.fit]??2));
  document.getElementById("flt").innerHTML = F.map(([k,t,fn])=>`<button class="tb" data-f="${k}" aria-pressed="${!q && k===cur}">${t} (${D.rows.filter(fn).length})</button>`).join("");
  document.querySelectorAll("[data-f]").forEach(b=>b.onclick=()=>{ cur=b.dataset.f; shown=15; document.getElementById("q").value=""; rows(); });
  document.getElementById("hint").textContent = q ? `${L.length} match${L.length===1?"":"es"}.` : {fit:"These pass every number rule and the margin did not leap in one go. Tap one for the reasons and the results.",jump:"These pass, but margin and sales leapt in the last two quarters. Check whether it is only a price spike.",note:"Companies where Claude read the latest earnings call.",dear:"The business is improving in the same way, but the price is above "+D.rule.max_pe+" times profit.",big:"The same improvement in companies worth over ₹"+fmt(D.rule.max_mcap)+" crore."}[cur];
  document.getElementById("rows").innerHTML = L.slice(0,shown).map(r=>`<details class="row" id="r-${esc(r.s)}"><summary>
    <div class="top"><button class="psym" data-p="${esc(r.s)}">${esc(r.s)}</button><span class="nm">${esc(r.n)}</span>${r.since && days(r.since)<=14 && D.first && r.since>D.first?'<span class="chip" style="--c:var(--up)">New</span>':""}<span class="chip" style="--c:${ST[r.st][1]}">${ST[r.st][0]}</span>${r.asm?'<span class="chip" style="--c:var(--down)">Surveillance</span>':""}${signs(r)}</div>
    <div class="kv"><div><span>Operating margin</span><b>${fmt(r.m0,1)}% to ${fmt(r.m1,1)}%</b></div><div><span>Sales growth a year</span><b>${pc(r.g)}</b></div><div><span>P/E</span><b>${fmt(r.pe,1)}</b>${r.one?' <small class="mid">check profit</small>':""}</div><div><span>Price and value</span><b>₹${fmt(r.px, r.px<100?2:0)}</b> <small class="mut">₹${fmt(r.mc)} cr</small></div></div>
    <div class="chg">${lead(r)}</div>${r.since?`<div class="when" style="margin-top:6px">On the list since ${dt(r.since)}${days(r.since)>0?`, ${pc(r.chg,1)} since`:""}</div>`:""}</summary>${body(r)}</details>`).join("") || `<p class="sub">Nothing here right now.</p>`;
  const m = document.getElementById("more"); m.hidden = L.length <= shown; m.textContent = `Show more (${L.length-shown} left)`;
}
D.first = D.rows.map(r=>r.since).filter(Boolean).concat((D.gone||[]).map(g=>g.d)).sort()[0];
document.getElementById("more").onclick = () => { shown += 20; rows(); };
["q","so"].forEach(i=>document.getElementById(i).oninput = () => { shown=15; rows(); });
if (!D.demo) rows();

// ---------- the feed ----------
let FEED = [], fshown = 25;
document.getElementById("fk").innerHTML = `<option value="">every kind</option>` + Object.entries(D.kinds).map(([k,t])=>`<option value="${k}">${esc(t)}</option>`).join("");
function feed(){
  const k = document.getElementById("fk").value, s = document.getElementById("fs").value, q = document.getElementById("fq").value.trim().toLowerCase();
  const L = FEED.filter(r => (!k || r.k===k) && (!s || (s==="up" ? r.up : s==="c" ? r.c===2 : r.mc && r.mc<10000)) && (!q || (r.s+" "+r.n+" "+r.t).toLowerCase().includes(q)));
  document.getElementById("fn").textContent = `${fmt(L.length)} change${L.length===1?"":"s"}${FEED.length?`, back to ${dt(FEED[FEED.length-1].d)}`:""}.`;
  document.getElementById("feed").innerHTML = L.slice(0,fshown).map(r=>`<li><div class="top"><button class="psym" data-p="${esc(r.s)}">${esc(r.s)}</button>${kind(r.k)}${r.sh?`<span class="when">${fmt(r.sh)}% of a year's sales</span>`:""}${r.c===2?'<span class="ok" style="font-size:.8rem;font-weight:600">On the list</span>':r.up?'<span class="ok" style="font-size:.8rem">Margin and sales rising</span>':""}<span class="when" style="margin-left:auto">${dt(r.d)}</span></div>
    <p>${r.vague?`<span class="mut">${esc(r.n)} filed this without a readable summary.</span>`:esc(r.t)} ${link(r.u,"Filing")}</p></li>`).join("") || `<li class="mut">Nothing matches.</li>`;
  const m = document.getElementById("fmore"); m.hidden = L.length <= fshown; m.textContent = `Show more (${fmt(L.length-fshown)} left)`;
}
document.getElementById("fmore").onclick = () => { fshown += 50; feed(); };
["fk","fs","fq"].forEach(i=>document.getElementById(i).oninput = () => { fshown=25; feed(); });
fetch("multibagger_feed.json", {cache:"no-cache"}).then(r=>r.ok?r.json():[]).catch(()=>[]).then(j=>{ FEED = j; feed(); });
if ((D.gone||[]).length){ document.getElementById("gonep").hidden = false;
  document.getElementById("gone").innerHTML = `<table><thead><tr><th class="l">Stock</th><th>Joined</th><th>Left</th><th>Change</th></tr></thead><tbody>${D.gone.map(g=>`<tr><td><button class="psym" data-p="${esc(g.s)}">${esc(g.s)}</button></td><td>${dt(g.d)}</td><td>${dt(g.out)}</td><td>${pc(g.chg,1)}</td></tr>`).join("")}</tbody></table>`; }
</script>
<script src="profile.js" defer></script>
</body>
</html>
"""
