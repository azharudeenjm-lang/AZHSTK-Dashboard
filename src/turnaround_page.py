"""Renders docs/turnaround.html: the Turnarounds tab."""
import json

from .config import DOCS
from .setups_page import TEMPLATE as _SETUPS


def render(payload):
    DOCS.mkdir(parents=True, exist_ok=True)
    blob = json.dumps(payload, separators=(",", ":"), allow_nan=False, default=str).replace("</", "<\\/")
    head = _SETUPS[:_SETUPS.index("</style>")].replace("<title>Trade setups: monthly, weekly, daily</title>", "<title>Turnarounds</title>")
    (DOCS / "turnaround.html").write_text(head + TEMPLATE.replace("__DATA__", blob), encoding="utf-8")


TEMPLATE = r"""
.tb{font:600 .85rem var(--font);border:1px solid var(--line);background:var(--panel);color:var(--ink);border-radius:999px;padding:6px 14px;cursor:pointer}
.tb[aria-pressed="true"]{background:var(--ink);color:var(--panel);border-color:var(--ink)}
.row{border:1px solid var(--line);border-radius:12px;margin:0 0 10px;background:var(--panel)}
.row>summary{list-style:none;cursor:pointer;padding:12px 14px}
.row>summary::-webkit-details-marker{display:none}
.row>summary:focus-visible{outline:2px solid var(--focus);outline-offset:2px;border-radius:12px}
.top{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:baseline}
.top .nm{color:var(--muted);font-size:.84rem;flex:1 1 160px;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.kv{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px 16px;margin:10px 0 0;font-size:.95rem}
@media(min-width:700px){.kv{grid-template-columns:repeat(4,minmax(0,1fr))}}
.kv div>span:first-child{display:block;color:var(--muted);font-size:.76rem}.kv b{font-weight:600}
.chg{margin:10px 0 0;font-size:.9rem;max-width:90ch}
.body{border-top:1px solid var(--line);padding:4px 14px 14px;font-size:.88rem}
.body h3{font-size:.92rem;margin:14px 0 4px}
.body p{margin:0 0 6px;max-width:85ch}
.when{color:var(--muted);font-size:.8rem}
.body a,.note a{color:var(--focus)}
.res td,.res th{white-space:normal}
.lst{padding-left:18px;margin:10px 0 0}
</style>
</head>
<body>
<div class="wrap">
<header>
  <h1>Turnarounds</h1>
  <div id="gsearch"></div>
  <nav aria-label="Dashboards"><a href="index.html">Sector rotation</a><a href="multibagger.html">Early multibaggers</a><a href="turnaround.html" aria-current="page">Turnarounds</a></nav>
</header>
<p class="stamp" id="gen"></p>
<section class="panel" id="warn" hidden></section>
<section class="panel">
  <h2>Troubled companies with a new owner</h2>
  <p class="sub">The pattern is CG Power: a company in trouble, a new owner takes control, then profit returns and debt falls. This is a list to study, not a list to buy. Many rescues fail (see the test below).</p>
  <div class="tools" role="group" aria-label="Which companies to show" id="flt"></div>
  <div class="tools"><input type="search" id="q" placeholder="Find a stock or owner" aria-label="Find a stock or owner"><label class="tog"><input type="checkbox" id="th"> Include tiny or rarely traded companies</label></div>
  <p class="sub" id="hint"></p>
  <div id="rows"></div>
</section>
<section class="panel" id="test" hidden>
  <h2>Would this have worked before?</h2>
  <p class="sub">37 beaten-down NSE companies where a new owner stepped in between 2011 and 2022, including ones later removed from NSE. Bought the day after the news and held for 3 years. ₹1 became:</p>
  <div class="tbl"><table class="res" id="tt"></table></div>
  <h3>Does waiting for proof help?</h3>
  <p class="sub">Of these, 15 had enough yearly results to test one rule: buy only after the first full year under the new owner shows profit up and debt under control.</p>
  <div class="tbl"><table class="res" id="pt"></table></div>
  <ul class="note lst">
    <li>Only 15 cases, and the rule was set while looking at them, so expect weaker results in future. Two newer cases that passed, Imagicaaworld and SEPC, fell about 40% in the next year.</li>
    <li>A strong new owner is not enough. Rescues by Reliance, Wilmar, JSW Steel, Brookfield and Zee lost money over 3 years.</li>
    <li>Most of the biggest winners were tiny companies that would have been hard to buy or sell. Lloyds Engineering and Dynacons are two.</li>
    <li>Companies taken over through the insolvency court are not in the 37. There the old shareholders often lost everything.</li></ul>
  <h3>What happened with CG Power</h3>
  <p class="note">Someone who bought in 2016 to 2018 first lost about 90%, as a fraud came out. The share price fell from about ₹90 to ₹5. Tube Investments, of the Murugappa group, announced its takeover in August 2020. A buyer the next trading day, at about ₹11, has made roughly 69 times the money. Waiting for the first full year of proof meant paying about ₹170, which has still grown about 4.6 times.</p>
  <details><summary>See all 37 cases</summary><div class="tbl"><table id="all"></table></div></details>
</section>
<section class="panel">
  <h2>How it works</h2>
  <ul class="note" style="padding-left:18px;margin:0" id="how"></ul>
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
const cr = v => v==null ? "–" : (v<0?"-":"")+"₹"+fmt(Math.abs(v), Math.abs(v)<10?1:0);
const nice = n => n===n.toUpperCase() ? n.toLowerCase().replace(/(^|[\s.(&-])([a-z])/g,(m,a,b)=>a+b.toUpperCase()) : n;
const own = n => nice(n).replace(/\s+(private|pvt\.?|limited|ltd\.?)(?=\s|$|\.)/gi,"").trim();
const days = s => s ? Math.round((new Date(D.today) - new Date(s))/864e5) : 1e6;
const ST = {yes:["Repair showing","var(--up)"], early:["Too early to tell","var(--focus)"], lender:["Lender","#5B6472"], wait:["Offer announced","var(--warn)"], no:["Not repaired","var(--down)"]};
const opn = r => r.ttm ?? r.op1;
document.getElementById("gen").textContent = D.demo ? "Demo data has no shareholding reports, so this page is empty." :
  `Updated ${D.generated}. Owners of ${fmt(D.companies)} NSE companies checked up to ${dt(D.own_at)}, results read on ${dt(D.res_at)}.`;
(function(){ const w = [], el = document.getElementById("warn");
  if (D.own_at && days(D.own_at) > 5) w.push(`The owner check has not refreshed since ${dt(D.own_at)}, so new deals may be missing.`);
  if (D.res_at && days(D.res_at) > 7) w.push(`The results have not refreshed since ${dt(D.res_at)}.`);
  if (w.length){ el.hidden = false; el.innerHTML = w.map(x=>`<p style="margin:0">${esc(x)}</p>`).join(""); el.style.borderLeft = "5px solid var(--warn)"; } })();

const HINT = {yes:"A full year under the new owner shows higher operating profit and debt under control, and the last four quarters still support it.",
  early:"The new owner has not completed a full financial year yet. In the past test, waiting for that year avoided most of the failures.",
  wait:"A takeover offer has been filed, but the new owner is not in the shareholding report yet. Some offers never complete.",
  no:"A full year has passed and profit or debt has not been fixed, or the gain did not last.",
  lender:"For banks and finance companies, operating profit and debt do not show the health of the business, so they are not graded."};
let cur = "yes";
function why(r){
  const x = [];
  if (r.fall!=null && r.fall<=D.rule.fall) x.push(`the price had fallen ${fmt(-r.fall)}% from its 3-year high`);
  if (r.loss!=null) x.push(`it lost ${cr(-r.loss)} crore in the year before`);
  return x.join(" and ");
}
function deal(r){
  if (r.wait) return `Takeover offer filed ${dt(r.d)}. Before that, ${why(r)}.`;
  return `${esc(own(r.by[0][0]))} ${r.by.length>1?"and partners ":""}took control: the owners' group now holds ${fmt(r.b)}%. Before the deal, ${why(r)}.`;
}
const flags = r => [r.slip?["Profit slipping","var(--warn)"]:0, r.back?["Gain did not last","var(--warn)"]:0, r.court?["Little public shareholding","var(--down)"]:0, r.thin?["Tiny or rarely traded","#5B6472"]:0].filter(Boolean).map(([t,c])=>`<span class="chip" style="--c:${c}">${t}</span>`).join("");
function body(r){
  const n = r.note;
  return `<div class="body">
  ${n?`<h3>Claude's note</h3><p>${esc(n.t)}</p><p><b>What could go wrong:</b> ${esc(n.r)}</p><p class="when">Written ${dt(n.d)}. It does not update by itself.</p>`:""}
  ${r.by.length?`<h3>Who owns it</h3><p><b>New:</b> ${r.by.map(([a,p])=>`${esc(nice(a))} (${fmt(p,1)}%)`).join(", ")}.</p>${r.old.length?`<p><b>Before:</b> ${r.old.map(([a,p])=>`${esc(nice(a))} (${fmt(p,1)}%)`).join(", ")}.</p>`:"<p><b>Before:</b> no controlling owner was listed.</p>"}`:""}
  ${r.court?`<p class="bad">The new owner holds more than 75%. That is usual after an insolvency case, and more shares may have to be sold to the public.</p>`:""}
  <h3>Results (₹ crore)</h3><div class="tbl"><table><thead><tr><th class="l">Year to</th>${r.hist.map(h=>`<th>${my(h[0])}</th>`).join("")}${r.ttm!=null?"<th>Last 4 quarters</th>":""}</tr></thead><tbody>
  ${[["Sales",1,null],["Operating profit",2,r.ttm],["Net profit",3,null],["Debt",4,r.dn]].map(([t,i,l])=>`<tr><td>${t}</td>${r.hist.map(h=>`<td>${fmt(h[i])}</td>`).join("")}${r.ttm!=null?`<td>${l==null?"–":`<b>${fmt(l)}</b>`}</td>`:""}</tr>`).join("")}</tbody></table></div>
  <p class="when" style="margin-top:6px">Operating profit leaves out other income and is before depreciation, interest and tax. ${r.dq?`Latest debt is from ${my(r.dq)}.`:""}</p>
  <p>${r.ev!=null&&r.ev<200?`Company value plus debt is ${fmt(r.ev)} times yearly operating profit. `:""}About ${r.tv==null?"–":"₹"+fmt(r.tv,r.tv<10?1:0)} crore trades a day.</p>
  <p>${[link(r.u,r.wait?"Offer filing":"Shareholding report"),link("https://www.screener.in/company/"+encodeURIComponent(r.s)+"/","Screener.in"),link("https://www.tradingview.com/chart/?symbol="+encodeURIComponent("NSE:"+r.s.replace(/[&-]/g,"_"))+"&interval=W","Weekly chart")].filter(Boolean).join(" · ")}</p></div>`;
}
function rows(){
  const q = document.getElementById("q").value.trim().toLowerCase(), th = document.getElementById("th").checked;
  const V = D.rows.filter(r => th || !r.thin);
  const L = q ? D.rows.filter(r => (r.s+" "+r.n+" "+r.by.map(b=>b[0]).join(" ")).toLowerCase().includes(q)) : V.filter(r => r.st===cur);
  document.getElementById("flt").innerHTML = Object.entries(ST).map(([k,[t]])=>`<button class="tb" data-f="${k}" aria-pressed="${!q && k===cur}">${t==="Lender"?"Lenders":t} (${V.filter(r=>r.st===k).length})</button>`).join("");
  document.querySelectorAll("[data-f]").forEach(b=>b.onclick=()=>{ cur=b.dataset.f; document.getElementById("q").value=""; rows(); });
  document.getElementById("hint").textContent = q ? `${L.length} match${L.length===1?"":"es"}.` : HINT[cur];
  document.getElementById("rows").innerHTML = L.map(r=>`<details class="row" id="r-${esc(r.s)}"><summary>
    <div class="top"><button class="psym" data-p="${esc(r.s)}">${esc(r.s)}</button><span class="nm">${esc(r.n)}</span><span class="chip" style="--c:${ST[r.st][1]}">${ST[r.st][0]}</span>${flags(r)}</div>
    <div class="kv"><div><span>Operating profit a year</span><b>${r.st==="lender"?"–":`${cr(r.op0)} to ${cr(opn(r))} cr`}</b></div><div><span>Debt</span><b>${r.st==="lender"?"–":`${cr(r.d0)} to ${cr(r.dn)} cr`}</b></div><div><span>Price since ${my(r.d)}</span><b>${pc(r.chg)}</b></div><div><span>Price and value</span><b>₹${fmt(r.px, r.px<100?2:0)}</b> <small class="mut">₹${fmt(r.mc)} cr</small></div></div>
    <div class="chg">${deal(r)}</div></summary>${body(r)}</details>`).join("") || `<p class="sub">Nothing here right now.</p>`;
}
["q","th"].forEach(i=>document.getElementById(i).oninput = rows);
if (!D.demo) rows();

const T = D.tests || {}, x = v => v==null ? "–" : `<span class="${v>=1?'ok':'bad'}">₹${fmt(v,2)}</span>`;
if (T.rows){
  document.getElementById("test").hidden = false;
  const tr = (t,a) => `<tr><td>${t}</td><td>${a.n}</td><td>${x(a.mid)}</td><td>${a.dbl}</td><td>${a.lost}</td><td>${a.half}</td><td>${a.beat}</td></tr>`;
  document.getElementById("tt").innerHTML = `<thead><tr><th class="l">Companies</th><th>Cases</th><th>Middle result</th><th>Doubled or more</th><th>Lost money</th><th>Lost half or more</th><th>Beat NIFTY 500</th></tr></thead><tbody>${tr("Easy to trade",T.trade)}${tr("Rarely traded",T.thin)}${tr("<b>All</b>",T.all)}</tbody>`;
  const nm = L => L.map(r=>`${esc(r[1])} ${x(r[2])}`).join(", ");
  document.getElementById("pt").innerHTML = `<thead><tr><th class="l">After the first full year</th><th class="l">What ₹1 became over the next 3 years</th></tr></thead><tbody><tr><td>Repair showed (5)</td><td class="l" style="text-align:left">${nm(T.proof)}</td></tr><tr><td>Repair did not show (8)</td><td class="l" style="text-align:left">${nm(T.fail)}</td></tr></tbody>`;
  document.getElementById("all").innerHTML = `<thead><tr><th class="l">Company</th><th class="l">New owner</th><th>Date</th><th>₹1 after 1 year</th><th>3 years</th><th>5 years</th></tr></thead><tbody>${[...T.rows].sort((a,b)=>b[6]-a[6]).map(r=>`<tr><td>${esc(r[1])}</td><td style="text-align:left">${esc(r[2])}</td><td>${my(r[3])}</td><td>${x(r[5])}</td><td>${x(r[6])}</td><td>${x(r[7])}</td></tr>`).join("")}</tbody>`;
}
if (D.rule){ const R = D.rule, o = Object.entries(D.out||{});
  document.getElementById("how").innerHTML = [
  `<b>New owner:</b> every NSE shareholding report is compared with the earlier ones. A company is picked when new names hold at least ${R.new}% and more than half of the controlling group's shares. Takeover offers are read from NSE filings. New deals appear by themselves.`,
  `<b>Trouble:</b> the price was at least ${-R.fall}% below its 3-year high just before the deal, or the last full year before it was a net loss.`,
  `<b>Repair showing:</b> the first full year or later under the new owner has operating profit at least ${fmt((R.op_up-1)*100)}% above the year before the deal, and debt is at most ${R.debt_op} times that profit or ${fmt(R.debt_eq*100)}% of shareholders' money. The last four quarters must also stay ${fmt((R.op_up-1)*100)}% above the old level.`,
  `<b>Tiny or rarely traded:</b> less than ₹${R.min_turn} crore a day or worth less than ₹${R.min_mcap} crore.`,
  `<b>Limits:</b> deals older than about ${R.years} years drop off. Results come from Yahoo Finance and can have gaps, so check them against the company's own report. The page cannot tell if a new owner is honest or able.`,
  o.length?`<b>Left out by hand</b> on ${dt(D.notes_at)}: ${o.map(([s,w])=>`${esc(s)} (${esc(w)})`).join(", ")}.`:""].filter(Boolean).map(t=>`<li>${t}</li>`).join(""); }
</script>
<script src="profile.js" defer></script>
</body>
</html>
"""
