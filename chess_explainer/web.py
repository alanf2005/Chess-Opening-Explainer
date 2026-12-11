"""Local web interface for the search engine (standard library only).

    python -m chess_explainer.web            # opens http://localhost:8000
    python -m chess_explainer.web --port 8080 --no-browser

Endpoints:
    /                    the search page
    /api/search?q=...&method=bm25+context&k=10&view=sections   JSON results
                         (view=passages returns the raw ranked fragments)
"""

import argparse
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .retrieval import METHODS, Searcher

SEARCHER = None
LOCK = threading.Lock()

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Chess Opening Explainer</title>
<style>
:root{--bg:#f6f4ef;--card:#fff;--ink:#1f1d1a;--muted:#6b6660;--line:#e3ded5;--accent:#7a4a1e;--tag:#efe7da;--moves:#f2efe9}
@media (prefers-color-scheme:dark){:root{--bg:#1a1917;--card:#24221f;--ink:#ece8e1;--muted:#a39d94;--line:#37342f;--accent:#d9a066;--tag:#3a332a;--moves:#2c2a26}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 Georgia,"Iowan Old Style",serif}
main{max-width:860px;margin:0 auto;padding:32px 16px 64px}
h1{font-size:28px;margin:0 0 4px;letter-spacing:-.01em}.sub{color:var(--muted);margin:0 0 24px;font-size:15px}
form{display:flex;gap:8px;flex-wrap:wrap}
input[type=text]{flex:1 1 320px;padding:12px 14px;font:inherit;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink)}
select,button{padding:10px 12px;font:14px system-ui,sans-serif;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink)}
button{background:var(--accent);color:#fff;border-color:var(--accent);cursor:pointer;font-weight:600}
.examples{margin:12px 0 0;font:13px system-ui,sans-serif;color:var(--muted)}
.examples a{color:var(--accent);cursor:pointer;margin-right:10px;text-decoration:underline dotted}
.status{font:13px system-ui,sans-serif;color:var(--muted);margin:20px 0 8px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin:12px 0}
.top{display:flex;justify-content:space-between;gap:12px;align-items:baseline;font:13px system-ui,sans-serif}
.tags span{background:var(--tag);border-radius:999px;padding:2px 9px;margin-right:6px;display:inline-block}
.rank{color:var(--muted)}.where{font:13px system-ui,sans-serif;color:var(--muted);margin:6px 0}
.moves{font:13px ui-monospace,Consolas,monospace;background:var(--moves);padding:4px 8px;border-radius:6px;display:inline-block;margin:2px 0 8px;overflow-wrap:anywhere}
.text{margin:0}.src{font:13px system-ui,sans-serif;margin-top:8px}.src a{color:var(--accent)}
.qterms{font:12px ui-monospace,Consolas,monospace;color:var(--muted);overflow-wrap:anywhere}
.view{font:13px system-ui,sans-serif;color:var(--muted);display:flex;align-items:center;gap:6px}
.part{margin:0 0 8px;padding:2px 8px;border-left:3px solid transparent;border-radius:2px}
.part.best{border-left-color:var(--accent);background:var(--tag)}
.part.matched{border-left-color:var(--line)}
.mv{font:12.5px ui-monospace,Consolas,monospace;color:var(--muted);white-space:nowrap}
.cut{font:13px system-ui,sans-serif;color:var(--muted);margin:0 0 6px 8px}
mark{background:none;color:inherit;font-weight:700;text-decoration:underline;text-decoration-color:var(--accent);text-underline-offset:3px}
.note{font:12px system-ui,sans-serif;color:var(--muted)}
.head{display:flex;gap:16px;align-items:flex-start;flex-wrap:wrap}
.head .meta{flex:1 1 300px;min-width:0}
.bd{flex:0 0 auto}
.board{display:grid;grid-template-columns:repeat(8,22px);grid-template-rows:repeat(8,22px);border:1px solid var(--line);border-radius:3px;overflow:hidden}
.board div{display:flex;align-items:center;justify-content:center;font-size:18px;line-height:1}
.board .l{background:#ecd9b9}.board .d{background:#b58863}
.board .w{color:#fff;text-shadow:0 0 1px #000,0 0 1px #000,0 0 1px #000}.board .b{color:#000}
.bdcap{font:11px system-ui,sans-serif;color:var(--muted);margin-top:4px;max-width:176px}
</style></head><body><main>
<h1>Chess Opening Explainer</h1>
<p class="sub">Search the ideas behind chess openings: plans, pawn structures, typical mistakes. Results come from annotated Lichess studies, the Wikibooks <i>Chess Opening Theory</i> book, Chess Stack Exchange answers and Wikipedia.</p>
<form id="f">
  <input type="text" id="q" placeholder="e.g. plans for black in the najdorf" autofocus>
  <select id="method">__METHODS__</select>
  <select id="k"><option>5</option><option selected>10</option><option>20</option></select>
  <button>Search</button>
  <label class="view"><input type="checkbox" id="full"> full sections</label>
  <label class="view"><input type="checkbox" id="frag"> fragments only</label>
</form>
<div class="examples">Try:
  <a>plans for black in the najdorf</a><a>minority attack in the queen's gambit</a><a>how to fight the london system</a><a>isolated queen pawn plans</a>
</div>
<div class="status" id="status"></div>
<div id="results"></div>
</main>
<script>
const $=s=>document.querySelector(s);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
async function run(){
  const q=$("#q").value.trim(); if(!q) return;
  $("#status").textContent="Searching...";
  const p=new URLSearchParams({q,method:$("#method").value,k:$("#k").value,view:$("#frag").checked?"passages":"sections",full:$("#full").checked?"1":"0"});
  try{
    const r=await fetch("/api/search?"+p); const d=await r.json();
    if(d.error){$("#status").textContent=d.error;$("#results").innerHTML="";return;}
    const terms=Object.entries(d.query_terms).sort((a,b)=>b[1]-a[1]).map(([t,w])=>t+":"+w.toFixed(2)).join("  ");
    $("#status").innerHTML=`${d.results.length} results for <b>${esc(q)}</b> with <code>${esc(d.method)}</code> in ${d.ms} ms<div class="qterms">query terms: ${esc(terms)}</div>`;
    const hl=(text,words)=>{let h=esc(text);if(!words||!words.length)return h;
      const re=new RegExp("(^|[^A-Za-z0-9])("+words.map(w=>esc(w).replace(/[.*+?^${}()|[\]\\]/g,"\\$&")).sort((a,b)=>b.length-a.length).join("|")+")(?=[^A-Za-z0-9]|$)","g");
      return h.replace(re,"$1<mark>$2</mark>");};
    const body=x=>{
      if(!x.parts) return `<p class="text">${hl(x.text,x.highlight)}</p>`;
      return (x.truncated_before?`<div class="cut">…</div>`:"")+
        x.parts.map(p=>(p.gap_before?`<div class="cut">…</div>`:"")+`<p class="part${p.best?" best":p.matched?" matched":""}">${p.moves_before?`<span class="mv">${esc(p.moves_before)}</span> `:""}${hl(p.text,x.highlight)}</p>`).join("")+
        (x.truncated_after?`<div class="cut">…</div>`:"");};
    const G={k:"\u265A",q:"\u265B",r:"\u265C",b:"\u265D",n:"\u265E",p:"\u265F"};
    const board=(epd,caption)=>{
      if(!epd) return "";
      const [pl,turn]=epd.split(" "); let cells=[];
      pl.split("/").forEach((row,r)=>{let c=0;for(const ch of row){
        if(/\d/.test(ch)){for(let i=0;i<+ch;i++){cells.push(`<div class="${(r+c)%2?"d":"l"}"></div>`);c++;}}
        else{cells.push(`<div class="${(r+c)%2?"d":"l"} ${ch===ch.toUpperCase()?"w":"b"}">${G[ch.toLowerCase()]}\uFE0E</div>`);c++;}}});
      return `<div class="bd"><div class="board" aria-label="board position">${cells.join("")}</div><div class="bdcap">${caption} · ${turn==="w"?"White":"Black"} to move</div></div>`;};
    const pos=x=>x.start_epd
      ? board(x.start_epd,"Chapter starts here; the moves above follow from this position")
      : board(x.epd,x.moves?"Position after the moves above":"Position discussed");
    const setup=x=>{const l=x.line_start;if(!l||!l.length)return false;return l[0][0]!==1||!l[0][1];};
    $("#results").innerHTML=d.results.map(x=>`<div class="card">
      <div class="top"><div class="tags"><span>${esc(x.family_name)}</span>${x.variation?`<span>${esc(x.variation.replace(/_/g," "))}</span>`:""}<span>${esc(x.source)}</span></div><div class="rank">#${x.rank} · ${x.score}</div></div>
      <div class="head"><div class="meta">
      <div class="where">${esc(x.title)} › ${esc(x.section)} — ${esc(x.author)}</div>
      ${x.moves?`<div class="moves" title="moves played before the best-matching part">${esc(x.moves)}</div>`:""}
      ${x.start_epd||setup(x)?`<div class="note">This chapter starts from a set-up position, not move 1; the earlier moves are not in the study. The board shows where it starts.</div>`:""}
      </div>${pos(x)}</div>
      ${body(x)}
      <div class="src"><a href="${esc(x.url)}" target="_blank" rel="noopener">Open source</a>${x.section_passages?` <span class="note">· ${x.matching_passages} of ${x.section_passages} parts of this section match</span>`:""}</div></div>`).join("")||"<p>No results.</p>";
  }catch(e){$("#status").textContent="Search failed: "+e;}
}
$("#f").addEventListener("submit",e=>{e.preventDefault();run();});
["#frag","#full"].forEach(id=>$(id).addEventListener("change",()=>{if($("#q").value.trim())run();}));
document.querySelectorAll(".examples a").forEach(a=>a.addEventListener("click",()=>{$("#q").value=a.textContent;run();}));
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/":
            opts = "".join(f'<option{" selected" if m == "bm25+context+prox" else ""}>{m}</option>' for m in METHODS)
            self._send(200, PAGE.replace("__METHODS__", opts), "text/html; charset=utf-8")
        elif url.path == "/api/search":
            params = parse_qs(url.query)
            q = params.get("q", [""])[0].strip()
            method = params.get("method", ["bm25+context+prox"])[0]
            try:
                k = max(1, min(50, int(params.get("k", ["10"])[0])))
            except ValueError:
                k = 10
            if not q:
                return self._send(400, json.dumps({"error": "empty query"}), "application/json")
            if method not in METHODS:
                return self._send(400, json.dumps({"error": f"unknown method {method}"}), "application/json")
            import time
            t0 = time.perf_counter()
            view = params.get("view", ["sections"])[0]
            with LOCK:
                if view == "passages":
                    results, qw = SEARCHER.search(q, method, k, return_query=True)
                    from .retrieval import _matching_words
                    for r in results:
                        r["highlight"] = sorted(_matching_words(r["text"], set(qw)))
                else:
                    full = params.get("full", ["0"])[0] == "1"
                    results, qw = SEARCHER.search_sections(q, method, k, full=full, return_query=True)
            ms = round((time.perf_counter() - t0) * 1000)
            body = {"query": q, "method": method, "ms": ms, "query_terms": qw, "results": results}
            self._send(200, json.dumps(body, ensure_ascii=False), "application/json; charset=utf-8")
        else:
            self._send(404, "not found", "text/plain")

    def log_message(self, fmt, *args):  # keep the terminal quiet
        pass


def main():
    global SEARCHER
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    print("Loading corpus and building indexes...")
    SEARCHER = Searcher()
    for field in ("text", "context"):
        SEARCHER.index(field)
    url = f"http://localhost:{args.port}"
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Ready: {len(SEARCHER.docs)} passages. Open {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
