"""The Deck's page: one HTML document, no framework, no build step, nothing loaded from the network.

House rules (kept by tests/test_deck.py):
  * every colour is a token in the first :root blocks; nothing below them writes a hex value
  * three nouns: project, session, runner (a "run" is one race or side task). Six state words, the same as
    the terminal: Needs you, Working, Done, Failed, Stopped, Stale
  * colour means state, not decoration; errors stay on screen until dismissed; nothing pops up unasked
"""

HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="dark light"><title>CHODE</title><link rel="icon" id="fav" href="data:,">
<style>
:root{--bg:#0c0c11;--panel:#13131a;--panel2:#1a1a23;--line:#272734;--text:#ececf3;--muted:#9a9aae;--code:#0f0f15;
--accent:#ff3fb3;--accent2:#2ee6ff;--on-accent:#0c0c11;--need:#ffcc3f;--work:#2ee6ff;--done:#3ddc84;--fail:#ff6b6b;--stale:#b79cff;
--add:#3ddc84;--del:#ff6b6b;--add-bg:#12281b;--del-bg:#2b1517;--shadow:#000000}
@media (prefers-color-scheme:light){:root:not([data-theme=dark]){--bg:#f6f6f9;--panel:#ffffff;--panel2:#eeeef4;--line:#d9d9e3;--text:#16161d;--muted:#5d5d70;--code:#f0f0f5;
--accent:#c2187f;--accent2:#00758a;--on-accent:#ffffff;--need:#8a5a00;--work:#00667a;--done:#12733a;--fail:#b3261e;--stale:#5b3fb0;
--add:#12733a;--del:#b3261e;--add-bg:#e2f5e9;--del-bg:#fbe6e4;--shadow:#8d8da0}}
:root[data-theme=light]{--bg:#f6f6f9;--panel:#ffffff;--panel2:#eeeef4;--line:#d9d9e3;--text:#16161d;--muted:#5d5d70;--code:#f0f0f5;
--accent:#c2187f;--accent2:#00758a;--on-accent:#ffffff;--need:#8a5a00;--work:#00667a;--done:#12733a;--fail:#b3261e;--stale:#5b3fb0;
--add:#12733a;--del:#b3261e;--add-bg:#e2f5e9;--del-bg:#fbe6e4;--shadow:#8d8da0}
:root{--mono:ui-monospace,SFMono-Regular,Menlo,Consolas,"Cascadia Mono",monospace;--sans:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;--r:10px}
*{box-sizing:border-box}html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 var(--sans);display:grid;grid-template:"top top" auto "rail view" 1fr "rail dock" auto / 248px 1fr}
button,input,select,textarea{font:inherit;color:inherit}
button{background:var(--panel2);border:1px solid var(--line);border-radius:8px;padding:6px 12px;cursor:pointer}
button:hover{border-color:var(--muted)}button:disabled{opacity:.5;cursor:default}
button.primary{background:var(--accent);border-color:var(--accent);color:var(--on-accent);font-weight:650}
button.quiet{background:none;border-color:transparent;color:var(--muted);padding:4px 8px}button.quiet:hover{color:var(--text);border-color:var(--line)}
:focus-visible{outline:2px solid var(--accent2);outline-offset:2px}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
kbd{font:11px var(--mono);border:1px solid var(--line);border-bottom-width:2px;border-radius:5px;padding:1px 5px;color:var(--muted)}
#top{grid-area:top;display:flex;align-items:center;gap:12px;padding:8px 14px;border-bottom:1px solid var(--line);background:var(--panel);min-width:0}
.brand{font-weight:900;letter-spacing:1px;font-size:17px;white-space:nowrap}.brand{display:flex;align-items:center;gap:7px}.brand .mk{flex:none}.brand b{color:var(--accent)}.brand i{color:var(--accent2);font-style:normal}
#proj{color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
#counts{display:flex;gap:6px;margin-left:auto}
.count{display:flex;gap:6px;align-items:center;padding:4px 10px;border-radius:999px;font-size:12.5px;color:var(--muted)}
.count b{font-variant-numeric:tabular-nums;color:var(--text)}.count.on{color:var(--text)}
.count.need.on{border-color:var(--need)}.count.need.on b{color:var(--need)}.count.fail.on b{color:var(--fail)}
#menuBtn{display:none}
#rail{grid-area:rail;border-right:1px solid var(--line);background:var(--panel);overflow-y:auto;padding:10px 8px}
#rail h2{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin:14px 8px 6px;font-weight:600}
.item{display:flex;align-items:center;gap:8px;width:100%;text-align:left;background:none;border:1px solid transparent;border-radius:8px;padding:6px 8px;min-width:0}
.item:hover{background:var(--panel2)}.item[aria-current=true]{background:var(--panel2);border-color:var(--line)}
.item .t{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.item small{color:var(--muted)}
.item.sub{padding-left:20px}.dot{width:7px;height:7px;border-radius:50%;background:var(--accent2);flex:none}
.pill{font-size:11.5px;border-radius:999px;padding:1px 8px;border:1px solid currentColor;white-space:nowrap;font-weight:600}
.s-need{color:var(--need)}.s-work{color:var(--work)}.s-done{color:var(--done)}.s-fail{color:var(--fail)}.s-stop{color:var(--muted)}.s-stale{color:var(--stale)}
#hq{width:100%;background:var(--panel2);border:1px solid var(--line);border-radius:8px;padding:5px 8px;margin:0 0 6px}
#view{grid-area:view;overflow-y:auto;min-width:0;position:relative}
.pane{display:none;padding:18px 22px;max-width:1100px;margin:0 auto}.pane.on{display:block}
.hint{color:var(--muted);margin:10px 0}.empty{color:var(--muted);text-align:center;margin:12vh auto;max-width:520px}
.empty h1{color:var(--text);font-size:20px;margin:0 0 8px}
.msg{margin:0 0 16px;max-width:860px}.msg.user{margin-left:auto;max-width:720px}
.msg.user .b{background:var(--panel2);border:1px solid var(--line);border-radius:14px 14px 4px 14px;padding:9px 13px;white-space:pre-wrap;overflow-wrap:anywhere}
.msg .who{font-size:11px;color:var(--muted);margin-bottom:3px;letter-spacing:.06em;text-transform:uppercase}
.b{overflow-wrap:anywhere}.b h1,.b h2,.b h3{margin:10px 0 6px;font-size:15px}.b p{margin:6px 0}.b ul,.b ol{margin:6px 0;padding-left:22px}.b a{color:var(--accent2)}
.b code,.card code{background:var(--code);border:1px solid var(--line);border-radius:5px;padding:1px 5px;font:12.5px var(--mono)}
.b pre,.card pre,pre.out{background:var(--code);border:1px solid var(--line);border-radius:var(--r);padding:10px;overflow:auto;font:12.5px/1.5 var(--mono);margin:6px 0}
.b pre code{background:none;border:0;padding:0}
details.work{margin:4px 0 12px;border-left:2px solid var(--line);padding-left:10px;max-width:860px}
details.work>summary{cursor:pointer;color:var(--muted);font-size:12.5px;list-style:none}details.work>summary::before{content:"▸ "}details.work[open]>summary::before{content:"▾ "}
.tool{font:12px var(--mono);color:var(--muted);margin:4px 0}.tool .n{color:var(--accent2)}
.tool details summary{cursor:pointer;list-style:none;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.tool details summary::before{content:"⎿ "}
.tool pre{white-space:pre-wrap;margin:4px 0 0;max-height:280px;overflow:auto;background:none;border:0;padding:0}
.notice{font:12px var(--mono);color:var(--muted);margin:6px 0;white-space:pre-wrap;overflow-wrap:anywhere}.notice.info{color:var(--accent2)}.notice.warn{color:var(--need)}
.err{border:1px solid var(--fail);border-radius:var(--r);padding:10px 12px;margin:8px 0;max-width:860px;display:flex;gap:10px;align-items:flex-start}
.err pre{flex:1;margin:0;white-space:pre-wrap;font:12.5px var(--mono);overflow-wrap:anywhere}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:12px 14px;margin:10px 0;max-width:860px}
.card.ask{border-color:var(--need)}.card.danger{border-color:var(--fail)}.card h3{margin:0 0 6px;font-size:13.5px}
.card .row{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}.resolved .row{display:none}.resolved summary{cursor:pointer}.resolved .card{margin:6px 0}
.card input{flex:1;min-width:160px;background:var(--panel2);border:1px solid var(--line);border-radius:8px;padding:7px 9px}
.diffpre .add{color:var(--add)}.diffpre .del{color:var(--del)}.diffpre .hunk{color:var(--accent2)}
.thinking{color:var(--muted);font:12px var(--mono)}
.head{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:0 0 14px}.head h1{font-size:17px;margin:0;flex:1;min-width:200px;overflow-wrap:anywhere}
.wall{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}
.runner{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:12px 14px;display:flex;flex-direction:column;gap:8px;min-width:0}
.runner.need{border-color:var(--need)}.runner .top{display:flex;align-items:center;gap:8px}.runner .top b{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.runner .meta{color:var(--muted);font-size:12.5px;font-variant-numeric:tabular-nums}.runner .last{font:12px var(--mono);color:var(--muted);min-height:2.6em;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow-wrap:anywhere}
.runner .wants{color:var(--need);font:12px var(--mono);overflow-wrap:anywhere}.runner .row{display:flex;gap:6px;flex-wrap:wrap}
.banner{border:1px solid var(--line);border-radius:var(--r);padding:10px 12px;margin:0 0 14px;white-space:pre-wrap;font:12.5px var(--mono);display:flex;gap:10px;align-items:flex-start}
.banner.ok{border-color:var(--done)}.banner.bad{border-color:var(--fail)}.banner span{flex:1;overflow-wrap:anywhere}
.files{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 12px}.files button{font:12px var(--mono)}
table.diff{width:100%;border-collapse:collapse;font:12.5px/1.45 var(--mono);table-layout:fixed;margin:0 0 18px;border:1px solid var(--line);border-radius:var(--r);overflow:hidden}
table.diff caption{text-align:left;padding:7px 10px;background:var(--panel2);font-weight:650;border-bottom:1px solid var(--line);overflow-wrap:anywhere}
table.diff td{padding:0 8px;vertical-align:top;white-space:pre-wrap;overflow-wrap:anywhere}
table.diff td.ln{width:46px;text-align:right;color:var(--muted);user-select:none;padding:0 6px}
table.diff td.ln button{all:unset;cursor:pointer;display:block;width:100%}table.diff td.ln button:hover,table.diff td.ln button:focus-visible{color:var(--accent2);text-decoration:underline}
tr.add td{background:var(--add-bg)}tr.del td{background:var(--del-bg)}tr.hunk td{color:var(--accent2);background:var(--panel2)}
tr.note td{background:var(--panel);padding:8px 10px;white-space:normal;font-family:var(--sans)}tr.note textarea{width:100%;min-height:54px;background:var(--panel2);border:1px solid var(--line);border-radius:8px;padding:7px 9px}
.noted{border-left:3px solid var(--accent2);padding:2px 8px;margin:4px 0;white-space:pre-wrap}
#dock{grid-area:dock;border-top:1px solid var(--line);background:var(--panel);padding:10px 14px}
#dock .line{display:flex;gap:8px;align-items:flex-end}
#box{flex:1;min-width:0;background:var(--panel2);border:1px solid var(--line);border-radius:12px;padding:10px 12px;resize:none;min-height:44px;max-height:200px;outline:0}
#box:focus{border-color:var(--accent2)}#dock .under{display:flex;gap:10px;align-items:center;margin-top:6px;color:var(--muted);font-size:12px;flex-wrap:wrap}
#dock select{background:var(--panel2);border:1px solid var(--line);border-radius:999px;padding:2px 8px;font-size:12px}
#dock.drag #box{border-color:var(--accent);border-style:dashed}
dialog{background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:14px;padding:0;width:min(620px,92vw);max-height:80vh;box-shadow:0 20px 60px var(--shadow)}
dialog::backdrop{background:var(--shadow);opacity:.55}
#pq{width:100%;border:0;border-bottom:1px solid var(--line);background:none;padding:14px 16px;outline:0;font-size:15px}
#plist{max-height:52vh;overflow:auto;padding:6px}#plist .item[aria-selected=true]{background:var(--panel2);border-color:var(--line)}
.sheet{padding:16px 18px;overflow:auto;max-height:80vh}.sheet h2{margin:0 0 10px;font-size:16px}.sheet label{display:flex;gap:10px;align-items:center;justify-content:space-between;padding:7px 0;border-bottom:1px solid var(--line)}
.sheet input[type=text],.sheet select{background:var(--panel2);border:1px solid var(--line);border-radius:8px;padding:5px 8px;min-width:150px}
.sheet dl{display:grid;grid-template-columns:auto 1fr;gap:6px 14px;margin:0}.sheet dt{white-space:nowrap}.sheet dd{margin:0;color:var(--muted)}
@media (max-width:760px){body{grid-template:"top" auto "view" 1fr "dock" auto / minmax(0,1fr)}#rail{display:none;position:fixed;inset:49px 0 0 0;z-index:5;border:0}body.menu #rail{display:block}
#menuBtn{display:inline-block}#proj,#palBtn{display:none}#top{gap:6px;padding:8px 10px}.count{padding:4px 8px}.count:not(.on){display:none}.pane{padding:12px}.wall{grid-template-columns:minmax(0,1fr)}
button{padding:9px 14px}.card .row button{flex:1}table.diff td.ln{width:34px}
#dock .line{flex-wrap:wrap}#box{flex:1 0 100%}#dock .line button{flex:1}#attachBtn{flex:0 0 auto!important}#dock select{max-width:60vw}.head h1{min-width:0;flex-basis:100%}}
@media (prefers-reduced-motion:reduce){*{scroll-behavior:auto!important;animation:none!important;transition:none!important}}
@media (forced-colors:active){.pill,.count,.card,.runner{border:1px solid CanvasText}}
</style></head>
<body>
<header id="top">
 <button id="menuBtn" class="quiet" aria-label="Sessions and runs">☰</button>
 <div class="brand"><img class="mk" id="mk" data-art="icon" alt="" width="26" height="26" src="data:image/webp;base64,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"><span><b>CH</b><i>ODE</i></span></div><div id="proj"></div>
 <nav id="counts" aria-label="What needs you">
  <button class="count need" data-go="need" title="Waiting for your answer"><b id="cNeed">0</b><span>Needs you</span></button>
  <button class="count work" data-go="work" title="Working right now"><b id="cWork">0</b><span>Working</span></button>
  <button class="count done" data-go="done" title="Finished, waiting for you to keep or drop"><b id="cDone">0</b><span>Done</span></button>
  <button class="count fail" data-go="fail" title="Failed or stopped reporting"><b id="cFail">0</b><span>Failed</span></button>
 </nav>
 <button id="palBtn" class="quiet" title="Jump anywhere, run anything"><span>Search </span><kbd>Ctrl K</kbd></button>
 <button id="setBtn" class="quiet" aria-label="Settings">⚙</button>
</header>
<aside id="rail" aria-label="Sessions and runs">
 <button class="item" id="navChat" data-view="chat"><span class="t">This session</span><span id="chatPill"></span></button>
 <h2>Runs</h2><div id="runs"></div>
 <h2>History</h2><input id="hq" type="search" placeholder="find a past session…" aria-label="Search past sessions"><div id="hist"></div>
</aside>
<main id="view">
 <section class="pane on" id="p-chat" aria-label="This session"><div id="chat"></div></section>
 <section class="pane" id="p-wall" aria-label="Run"></section>
 <section class="pane" id="p-runner" aria-label="Runner"></section>
 <section class="pane" id="p-diff" aria-label="Changes"></section>
</main>
<footer id="dock">
 <div class="line">
  <textarea id="box" rows="1" aria-label="Message" placeholder="Say what to build or fix…"></textarea>
  <button id="attachBtn" class="quiet" title="Attach a file (or drop one here)" aria-label="Attach a file">📎</button><input id="file" type="file" hidden>
  <button id="stopBtn" hidden>Stop</button>
  <button id="raceBtn" title="Several brains try it at once, each in its own copy of the project. You keep the best. (Ctrl Enter)">Race</button>
  <button id="sideBtn" title="One runner does it in the background while you keep working here">Side</button>
  <button id="sendBtn" class="primary">Send</button>
 </div>
 <div class="under"><label>Permissions <select id="mode" aria-label="Permission mode"><option value="plan">plan · look, don’t touch</option><option value="ask">ask · asks before every change</option><option value="edits">edits · edits freely, asks before commands</option><option value="yolo">yolo · asks only before dangerous commands</option></select></label>
  <span id="brain"></span><span id="meter"></span><span id="dockNote"></span></div>
</footer>
<div id="live" class="sr" aria-live="polite"></div>
<dialog id="palette" aria-label="Search"><input id="pq" placeholder="Jump to a runner, a session, a command…" aria-label="Search"><div id="plist" role="listbox"></div></dialog>
<dialog id="sheet"><div class="sheet" id="sheetBody"></div></dialog>
<script>
"use strict";
const T='__TOKEN__',VER='__VERSION__';
const $=id=>document.getElementById(id), api=p=>`/t/${T}/${p}`;
const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const get=p=>fetch(api(p)).then(r=>r.json());
const post=(p,b)=>fetch(api(p),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b||{})}).then(r=>r.json());
const WORD={queued:'Working',starting:'Working',working:'Working',checking:'Checking',waiting:'Needs you',done:'Done',failed:'Failed',stopped:'Stopped',lost:'Stale'};
const CLS={queued:'work',starting:'work',working:'work',checking:'work',waiting:'need',done:'done',failed:'fail',stopped:'stop',lost:'stale'};
const pill=s=>`<span class="pill s-${CLS[s]||'stop'}">${WORD[s]||esc(s)}</span>`;
const clock=s=>{s=Math.max(0,s|0);const m=(s/60|0)%60,h=s/3600|0;return (h?h+':'+String(m).padStart(2,'0'):m)+':'+String(s%60).padStart(2,'0')};
const brain=r=>r.model?`${r.provider} · ${r.model}`:r.provider;
const plain=s=>String(s||'').replace(/\*\*|`/g,'');
const S={view:'chat',run:null,n:null,st:{},fleet:{runs:[],counts:{}},seen:{},unread:{},notes:[],diff:null,off:0,banner:null,busy:false,hist:[]};

function md(s){s=esc(s);const f=[];s=s.replace(/```([\w-]*)\n([\s\S]*?)```/g,(m,l,c)=>{f.push(`<pre><code>${c}</code></pre>`);return `\u0000${f.length-1}\u0000`});
 s=s.replace(/^### (.*)$/gm,'<h3>$1</h3>').replace(/^## (.*)$/gm,'<h2>$1</h2>').replace(/^# (.*)$/gm,'<h1>$1</h1>');
 s=s.replace(/\*\*([^*\n]+)\*\*/g,'<b>$1</b>').replace(/`([^`\n]+)`/g,'<code>$1</code>').replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g,'<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
 s=s.replace(/^(?:[-*] .*(?:\n|$))+/gm,b=>'<ul>'+b.trim().split('\n').map(l=>'<li>'+l.replace(/^[-*] /,'')+'</li>').join('')+'</ul>');
 s=s.replace(/^(?:\d+[.)] .*(?:\n|$))+/gm,b=>'<ol>'+b.trim().split('\n').map(l=>'<li>'+l.replace(/^\d+[.)] /,'')+'</li>').join('')+'</ol>');
 s=s.split(/\n{2,}/).map(p=>/^<(h\d|ul|ol|pre)/.test(p.trim())||/\u0000/.test(p)?p:`<p>${p.replace(/\n/g,'<br>')}</p>`).join('');
 return s.replace(/\u0000(\d+)\u0000/g,(m,i)=>f[i])}
function diffHtml(d){return d.split('\n').map(l=>{const c=l.startsWith('+')&&!l.startsWith('+++')?'add':l.startsWith('-')&&!l.startsWith('---')?'del':l.startsWith('@@')?'hunk':'';return `<span class="${c}">${esc(l)}</span>`}).join('\n')}
function say(t){$('live').textContent=t}

/* One transcript renderer for the session and for every runner: same events, same look. */
class Transcript{
 constructor(el,answer){this.el=el;this.answer=answer;this.cur=null;this.text='';this.work=null;this.steps=0;this.think=null}
 clear(){this.el.innerHTML='';this.cur=null;this.work=null;this.think=null}
 add(html,cls,into){const d=document.createElement('div');d.className=cls||'';d.innerHTML=html;(into||this.el).appendChild(d);return d}
 bot(){if(!this.cur){this.work=null;this.cur=this.add('<div class="who">chode</div><div class="b"></div>','msg bot');this.text=''}return this.cur.querySelector('.b')}
 group(){if(!this.work){this.work=document.createElement('details');this.work.className='work';this.work.innerHTML='<summary></summary>';this.el.appendChild(this.work);this.steps=0}
  this.steps++;this.work.querySelector('summary').textContent=`Worked · ${this.steps} step${this.steps>1?'s':''}`;return this.work}
 handle(ev){switch(ev.kind){
  case 'reset':this.clear();break;
  case 'user':this.cur=null;this.work=null;this.add(`<div class="who">you</div><div class="b">${esc(ev.text)}</div>`,'msg user');break;
  case 'text_start':this.cur=null;break;
  case 'text_delta':{const b=this.bot();this.text+=ev.text;b.innerHTML=md(this.text);break}
  case 'text_end':{if(!(ev.text||this.text).trim()){this.cur=null;break}const b=this.bot();b.innerHTML=md(ev.text||this.text);this.cur=null;break}
  case 'tool_start':{this.cur=null;const t=this.add(`<span class="n">${esc(ev.name)}</span> ${esc(ev.preview||'')}`,'tool',this.group());t.dataset.name=ev.name;break}
  case 'tool_result':{const g=this.group();this.steps--;g.querySelector('summary').textContent=`Worked · ${this.steps} step${this.steps>1?'s':''}`;
   const el=[...g.querySelectorAll('.tool')].reverse().find(e=>e.dataset.name===ev.name&&!e.querySelector('details'));const first=(ev.result||'').split('\n')[0].slice(0,140);
   (el||this.add('','tool',g)).insertAdjacentHTML('beforeend',`<details><summary>${esc(first)}</summary><pre>${esc(ev.result||'')}</pre></details>`);break}
  case 'tool_denied':this.add(`denied ${esc(ev.name)}`,'notice warn');break;
  case 'notice':if(ev.level==='error'){this.cur=null;this.work=null;const e=this.add(`<pre>${esc(ev.text||'')}</pre><button class="quiet" data-copy>Copy</button><button class="quiet" data-dismiss aria-label="Dismiss">✕</button>`,'err');e.setAttribute('role','alert')}
   else this.add(esc(ev.text||''),'notice '+(ev.level||''));break;
  case 'thinking':if(ev.on){if(!this.think)this.think=this.add(esc(ev.label||'thinking')+'…','thinking')}else if(this.think){this.think.remove();this.think=null}break;
  case 'permission':this.perm(ev);break;
  case 'question':this.ask(ev);break;
  case 'resolved':{const c=this.el.querySelector(`[data-ask="${ev.id}"]`);if(c&&!c.classList.contains('resolved')){c.classList.add('resolved');const yes=['y','a','p','yes'].includes(ev.answer);
   const what=c.dataset.what||'';const inner=c.innerHTML;c.className='notice resolved';c.innerHTML=c.dataset.q?`you answered: ${esc(ev.answer==null?'(nothing)':ev.answer)}`:`<details><summary>${yes?'✓ allowed':'✕ denied'} ${esc(what)}</summary><div class="card">${inner}</div></details>`}break}}
  if(this.el.offsetParent)this.el.closest('#view').scrollTop=1e9}
 perm(ev){this.cur=null;this.work=null;const dang=!!ev.danger;
  const c=this.add(`<h3>${dang?'Dangerous: ':''}allow <code>${esc(ev.name)}</code>?</h3><div class="notice">${esc(ev.describe||'')}</div>`+
   (ev.outside?`<div class="notice warn">writes outside the project folder: ${esc(ev.outside)}</div>`:'')+(ev.sensitive?`<div class="notice warn">this file usually holds secrets (${esc(ev.sensitive)})</div>`:'')+
   (dang?`<div class="notice warn">${esc(ev.danger)}</div>`:'')+(ev.diff?`<pre class="diffpre">${diffHtml(ev.diff)}</pre>`:'')+'<div class="row"></div>','card ask'+(dang?' danger':''));
  c.dataset.ask=ev.id;c.dataset.what=`${ev.name} ${ev.describe||''}`.slice(0,160);const row=c.querySelector('.row');const mk=(l,a,cls)=>{const b=document.createElement('button');b.textContent=l;if(cls)b.className=cls;b.onclick=()=>this.answer(ev.id,a);row.appendChild(b);return b};
  if(dang){mk('Deny','n','primary');mk('Yes, do it','yes','')}else{mk('Allow','y','primary').dataset.allow='1';mk('Always allow this tool','a','');if(ev.can_prefix)mk(`Always allow "${ev.prefix_word}…"`,'p','');mk('Deny','n','')}}
 ask(ev){this.cur=null;this.work=null;const c=this.add(`<h3>CHODE asks</h3><div>${esc(ev.question)}</div><div class="row"><input aria-label="Your answer"><button class="primary">Answer</button></div>`,'card ask');c.dataset.ask=ev.id;c.dataset.q='1';
  const inp=c.querySelector('input'),go=()=>this.answer(ev.id,inp.value);c.querySelector('button').onclick=go;inp.onkeydown=e=>{if(e.key==='Enter')go()}}
}
document.addEventListener('click',e=>{const t=e.target;if(t.dataset&&'copy' in t.dataset){navigator.clipboard&&navigator.clipboard.writeText(t.parentElement.querySelector('pre').textContent);t.textContent='Copied'}
 if(t.dataset&&'dismiss' in t.dataset)t.parentElement.remove()});

const chat=new Transcript($('chat'),(id,a)=>post('answer',{id,answer:a}));
let runnerView=null;

/* ---------- views ---------- */
function show(view,run,n){S.view=view;if(run!==undefined)S.run=run;if(n!==undefined)S.n=n;document.body.classList.remove('menu');
 for(const v of ['chat','wall','runner','diff'])$('p-'+v).classList.toggle('on',v===view);
 if(view==='runner'){S.off=0;$('p-runner').innerHTML='';runnerView=null;renderRunner();pollRunner()}
 if(view==='diff'){S.diff=null;S.notes=[];S.editing=null;renderDiff();loadDiff()}
 if(view==='wall')renderWall();
 if(S.run&&S.n&&(view==='runner'||view==='diff'))delete S.unread[S.run+'/'+S.n];
 renderRail();dockFor()}
const curRun=()=>S.fleet.runs.find(r=>r.id===S.run);
const curRunner=()=>{const r=curRun();return r&&r.runners.find(x=>x.n===S.n)};
function dockFor(){const r=S.view==='runner'||S.view==='diff'?curRunner():null;const tell=r&&!r.gone;
 $('box').placeholder=tell?`Tell runner ${r.n} what to do next…`:'Say what to build or fix…';$('sendBtn').textContent=tell?'Tell':'Send';
 $('raceBtn').hidden=$('sideBtn').hidden=!!tell;$('stopBtn').hidden=!(S.busy&&!tell);$('dockNote').textContent=''}

function renderRail(){$('navChat').setAttribute('aria-current',S.view==='chat');
 const w=(S.st.waiting||[]).length;$('chatPill').innerHTML=w?pill('waiting'):S.busy?pill('working'):'';
 const order={waiting:0,failed:1,lost:1,working:2,starting:2,queued:2,checking:2,done:3,stopped:4};
 $('runs').innerHTML=S.fleet.runs.length?S.fleet.runs.map(run=>{
  const rs=run.runners.filter(r=>!r.gone).sort((a,b)=>(order[a.status]??9)-(order[b.status]??9)||a.n-b.n);
  return `<button class="item" data-view="wall" data-run="${esc(run.id)}" aria-current="${S.view==='wall'&&S.run===run.id}"><span class="t">${esc(run.kind==='side'?'Side: ':'Race: ')}${esc(run.task)}</span></button>`+
   rs.map(r=>`<button class="item sub" data-view="runner" data-run="${esc(run.id)}" data-n="${r.n}" aria-current="${(S.view==='runner'||S.view==='diff')&&S.run===run.id&&S.n===r.n}">${S.unread[run.id+'/'+r.n]?'<span class="dot" title="New since you last looked"></span>':''}<span class="t">${r.n} · ${esc(brain(r))}</span>${pill(r.status)}</button>`).join('')+
   (run.can_undo?`<button class="item sub" data-undo="${esc(run.id)}"><span class="t">Undo the keep (runner ${run.kept})</span></button>`:'')}).join(''):'<div class="hint" style="padding:0 8px">No runs yet. Type a task and press Race.</div>'}
function renderCounts(){const c=S.fleet.counts||{};for(const [k,id] of [['need','cNeed'],['work','cWork'],['done','cDone'],['fail','cFail']]){$(id).textContent=c[k]||0;$(id).parentElement.classList.toggle('on',!!c[k])}
 document.title=(c.need?`(${c.need}) `:'')+'CHODE'+(S.st.project?' · '+S.st.project:'');favicon(c.need||0)}
let favN=-1;function favicon(n){if(n===favN)return;favN=n;const cv=document.createElement('canvas');cv.width=cv.height=32;const g=cv.getContext('2d');const css=getComputedStyle(document.documentElement);
 const mk=$('mk');g.textAlign='center';if(mk&&mk.complete&&mk.naturalWidth)g.drawImage(mk,0,0,32,32);else{g.fillStyle=css.getPropertyValue('--panel2');g.fillRect(0,0,32,32);g.fillStyle=css.getPropertyValue('--accent');g.font='900 20px sans-serif';g.fillText('C',16,23)}
 if(n){g.fillStyle=css.getPropertyValue('--need');g.beginPath();g.arc(24,8,8,0,7);g.fill();g.fillStyle=css.getPropertyValue('--bg');g.font='700 11px sans-serif';g.fillText(String(Math.min(n,9)),24,12)}
 $('fav').href=cv.toDataURL()}
{const mk=$('mk');if(mk)mk.addEventListener('load',()=>{const n=favN;favN=-1;favicon(n<0?0:n)})}

function actions(run,r,where){const live=['queued','starting','working','waiting','checking'].includes(r.status);const b=[];
 if(r.status==='waiting'&&r.waiting&&r.waiting.kind==='permission'&&!r.waiting.danger&&where==='wall'){b.push(`<button class="primary" data-ans="y" data-run="${esc(run.id)}" data-n="${r.n}" data-id="${esc(r.waiting.id)}">Allow</button><button data-ans="n" data-run="${esc(run.id)}" data-n="${r.n}" data-id="${esc(r.waiting.id)}">Deny</button>`)}
 if(where!=='runner')b.push(`<button data-view="runner" data-run="${esc(run.id)}" data-n="${r.n}">Open</button>`);
 if(r.files&&where!=='diff')b.push(`<button data-view="diff" data-run="${esc(run.id)}" data-n="${r.n}">See changes</button>`);
 if(!live&&r.files)b.push(`<button class="${r.status==='done'&&where!=='wall'?'primary':''}" data-keep="${r.n}" data-run="${esc(run.id)}">Keep</button>`);
 if(live)b.push(`<button data-stop="${r.n}" data-run="${esc(run.id)}">Stop</button>`);else b.push(`<button class="quiet" data-drop="${r.n}" data-run="${esc(run.id)}">Drop</button>`);
 return b.join('')}
function metaLine(r){const f=r.files?`${r.files} file${r.files>1?'s':''} +${r.added} −${r.deleted}`:'no changes yet';const chk=r.check?(r.check.code===0?' · check passed':` · check failed (exit ${r.check.code})`):'';
 return `${clock(r.elapsed)} · ${f}${chk}${r.plan?'':r.cost?` · $${r.cost.toFixed(3)}`:''}`}
function bannerHtml(){if(!S.banner)return '';const b=S.banner;return `<div class="banner ${b.ok?'ok':'bad'}" role="status"><span>${esc(b.text)}</span><button class="quiet" data-banner aria-label="Dismiss">✕</button></div>`}
function renderWall(){const run=curRun(),el=$('p-wall');
 if(!run){el.innerHTML=bannerHtml()+`<div class="empty"><h1>Nothing running</h1><p>Type a task below and press <b>Race</b>: several brains try it at once, each in its own copy of your project, and you keep the best. <b>Side</b> runs one in the background while you keep working here.</p></div>`;return}
 const rs=run.runners.filter(r=>!r.gone);
 el.innerHTML=bannerHtml()+`<div class="head"><h1>${esc(run.kind==='side'?'Side task':'Race')}: ${esc(run.task)}</h1>${run.can_undo?`<button data-undo="${esc(run.id)}">Undo the keep</button>`:''}${rs.length?`<button class="quiet" data-drop="all" data-run="${esc(run.id)}">Drop all</button>`:''}</div>`+
 (rs.length?'<div class="wall">'+rs.map(r=>`<article class="runner ${r.status==='waiting'?'need':''}" aria-label="Runner ${r.n}"><div class="top"><b>${r.n} · ${esc(brain(r))}</b>${pill(r.status)}</div>
  <div class="meta">${metaLine(r)}</div>${r.status==='waiting'&&r.waiting?`<div class="wants">wants: ${esc(r.waiting.summary)}</div>`:r.status==='failed'?`<div class="wants s-fail">${esc(r.error||'failed')}</div>`:r.status==='lost'?`<div class="wants s-stale">stopped reporting. Was its window closed? Tell it to continue, or drop it.</div>`:`<div class="last">${esc(plain(r.status==='done'?(r.final||'').split('\n')[0]:r.last||''))}</div>`}${r.hidden_note?`<div class="wants">also changed, outside any diff: ${esc(r.hidden_note)}</div>`:''}
  <div class="row">${actions(run,r,'wall')}</div></article>`).join('')+'</div>':`<p class="hint">${run.kept?`Runner ${run.kept} was kept. Its changes are in your project now.`:'This run has been cleared.'}</p>`)}
function renderRunner(){const run=curRun(),r=curRunner(),el=$('p-runner');if(!run||!r){el.innerHTML='<p class="hint">That runner is gone.</p>';return}
 let head=el.querySelector('.head');if(!head){el.innerHTML=`<div id="rb"></div><div class="head"></div><div id="rt"></div>`;head=el.querySelector('.head');runnerView=new Transcript($('rt'),(id,a)=>post('fleet/answer',{run:S.run,n:S.n,id,answer:a}))}
 $('rb').innerHTML=bannerHtml();
 head.innerHTML=`<button class="quiet" data-view="wall" data-run="${esc(run.id)}">← ${esc(run.kind==='side'?'Side task':'Race')}</button><h1>Runner ${r.n} · ${esc(brain(r))}</h1>${pill(r.status)}<span class="meta">${metaLine(r)}</span>${actions(run,r,'runner')}`}
async function pollRunner(){if(S.view!=='runner'||!S.run)return;const key=S.run+'/'+S.n;const d=await get(`fleet/events?run=${encodeURIComponent(S.run)}&n=${S.n}&from=${S.off}`).catch(()=>null);
 if(d&&d.events&&S.view==='runner'&&key===S.run+'/'+S.n&&runnerView){S.off=d.next;d.events.forEach(e=>runnerView.handle(e))}}

/* ---------- changes + review notes ---------- */
function parseDiff(text){const files=[];let f=null,o=0,n=0,lo=0,ln=0;for(const line of text.split('\n')){
  if(lo>0||ln>0){const c=line[0];   /* inside a hunk: the header said how many old and new lines follow */
   if(c==='+'){f.rows.push({t:'add',n:n++,text:line.slice(1)});ln--}else if(c==='-'){f.rows.push({t:'del',o:o++,text:line.slice(1)});lo--}
   else if(c==='\\'){}else{f.rows.push({t:'ctx',o:o++,n:n++,text:line.slice(1)});lo--;ln--}continue}
  if(line.startsWith('diff --git ')){f={path:line.replace(/^diff --git a\/.* b\//,''),rows:[]};files.push(f);continue}if(!f)continue;
  if(line.startsWith('@@')){const m=/^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/.exec(line);if(m){o=+m[1];n=+m[3];lo=m[2]===undefined?1:+m[2];ln=m[4]===undefined?1:+m[4]}f.rows.push({t:'hunk',text:line});continue}
  if(line.startsWith('Binary ')||line.startsWith('GIT binary patch'))f.rows.push({t:'hunk',text:'binary file changed'})}
 return files}
async function loadDiff(){const run=S.run,n=S.n;const d=await get(`fleet/diff?run=${encodeURIComponent(run)}&n=${n}`).catch(()=>null);if(S.view!=='diff'||run!==S.run||n!==S.n)return;
 if(d&&d.diff!==undefined){const files=parseDiff(d.diff),stat=d.files||[];if(files.length===stat.length)files.forEach((f,i)=>{f.path=stat[i].path});   /* the real name, however git had to quote it */
  S.diff={files,stat}}else S.diff={error:(d&&d.error)||'could not load the changes'};renderDiff()}
function renderDiff(){const run=curRun(),r=curRunner(),el=$('p-diff');if(!run||!r){el.innerHTML='<p class="hint">That runner is gone.</p>';return}
 let h=bannerHtml()+`<div class="head"><button class="quiet" data-view="runner" data-run="${esc(run.id)}" data-n="${r.n}">← Runner ${r.n}</button><h1>What runner ${r.n} changed</h1>${pill(r.status)}${actions(run,r,'diff')}</div>`;
 if(!S.diff){el.innerHTML=h+'<p class="hint">Loading…</p>';return}if(S.diff.error){el.innerHTML=h+`<div class="err" role="alert"><pre>${esc(S.diff.error)}</pre></div>`;return}
 if(r.hidden_note)h+=`<p class="hint s-need">Also in its copy, but not in any diff (a keep does not bring these over): ${esc(r.hidden_note)}</p>`;
 if(!S.diff.files.length){el.innerHTML=h+`<p class="hint">${r.hidden_note?'Nothing else: no change a diff can show.':'This runner has not changed anything.'}</p>`;return}
 h+=`<p class="hint">Click a line number to leave a note. Your notes go back to the runner with the code they point at, so it knows exactly what you mean.</p>`;
 h+='<div class="files">'+S.diff.stat.map((f,i)=>`<button class="quiet" data-jump="f${i}">${esc(f.status)} ${esc(f.path)} <span class="s-done">+${f.added}</span> <span class="s-fail">−${f.deleted}</span></button>`).join('')+'</div>';
 S.diff.files.forEach((f,i)=>{h+=`<table class="diff" id="f${i}"><caption>${esc(f.path)}</caption><tbody>`;f.rows.forEach((row,j)=>{
   if(row.t==='hunk'){h+=`<tr class="hunk"><td class="ln"></td><td class="ln"></td><td>${esc(row.text)}</td></tr>`;return}
   const lab=row.t==='del'?`old line ${row.o}`:`line ${row.n}`;const btn=(v,side)=>v==null?'':`<button data-note="${i}:${j}" aria-label="Note on ${esc(f.path)} ${lab}">${v}</button>`;
   h+=`<tr class="${row.t}"><td class="ln">${btn(row.o)}</td><td class="ln">${btn(row.n)}</td><td>${row.t==='add'?'+':row.t==='del'?'−':' '}${esc(row.text)}</td></tr>`;
   for(const nt of S.notes.filter(x=>x.f===i&&x.r===j))h+=`<tr class="note"><td colspan="3"><div class="noted">${esc(nt.text)}</div><button class="quiet" data-unnote="${nt.id}">Remove</button></td></tr>`;
   if(S.editing===i+':'+j)h+=`<tr class="note"><td colspan="3"><textarea id="noteBox" aria-label="Your note" placeholder="What should change here?"></textarea><div class="row" style="display:flex;gap:6px;margin-top:6px"><button class="primary" data-savenote="${i}:${j}">Add note</button><button class="quiet" data-cancelnote>Cancel</button></div></td></tr>`});
  h+='</tbody></table>'});
 if(S.notes.length)h+=`<div class="card"><h3>${S.notes.length} note${S.notes.length>1?'s':''} ready</h3><div class="row"><button class="primary" data-sendnotes>Send to runner ${r.n}</button><button class="quiet" data-clearnotes>Discard notes</button></div></div>`;
 el.innerHTML=h;const nb=$('noteBox');if(nb)nb.focus()}
function notesText(){const run=curRun();return 'Review notes on your changes. Each one quotes the line it is about.\n\n'+S.notes.map((nt,k)=>{const f=S.diff.files[nt.f],row=f.rows[nt.r];
 const where=row.t==='del'?`a line you removed (was line ${row.o})`:`line ${row.n}`;return `${k+1}. ${f.path}, ${where}:\n   > ${row.text.trim()||'(blank line)'}\n   ${nt.text.replace(/\n/g,'\n   ')}`}).join('\n\n')}

/* ---------- actions (one delegated listener) ---------- */
async function act(p,b,okText){const r=await post(p,b).catch(e=>({ok:false,error:String(e)}));
 if(r.error||r.text){S.banner={ok:!!r.ok&&!r.error,text:r.error||r.text};}else if(okText){S.banner={ok:true,text:okText}}
 await pollFleet();if(S.view==='wall')renderWall();if(S.view==='runner')renderRunner();if(S.view==='diff')renderDiff();return r}
document.addEventListener('click',async e=>{const t=e.target.closest('button');if(!t)return;const d=t.dataset;
 if(d.view){show(d.view,d.run,d.n?+d.n:undefined);return}
 if(d.go){const want={need:['waiting'],work:['queued','starting','working','checking'],done:['done','stopped'],fail:['failed','lost']}[d.go];
  if(d.go==='need'&&(S.st.waiting||[]).length){show('chat');return}
  for(const run of S.fleet.runs){const r=run.runners.find(x=>!x.gone&&want.includes(x.status));if(r){show(d.go==='need'?'runner':'wall',run.id,r.n);return}}show(d.go==='work'&&S.busy?'chat':'wall',S.fleet.runs[0]&&S.fleet.runs[0].id);return}
 if(d.ans){t.disabled=true;await act('fleet/answer',{run:d.run,n:+d.n,id:d.id,answer:d.ans});return}
 if(d.keep){t.disabled=true;const r=await act('fleet/keep',{run:d.run,n:+d.keep});if(r.ok)show('wall',d.run);return}
 if(d.drop){t.disabled=true;await act('fleet/drop',{run:d.run,n:d.drop==='all'?0:+d.drop});if(S.view!=='wall')show('wall',d.run);return}
 if(d.stop){t.disabled=true;await act('fleet/stop',{run:d.run,n:+d.stop},'Stopped. What it did so far is still there.');return}
 if(d.undo){t.disabled=true;await act('fleet/undo',{run:d.undo});return}
 if('banner' in d){S.banner=null;t.parentElement.remove();return}
 if(d.jump){const el=$(d.jump);if(el)el.scrollIntoView({block:'start'});return}
 if(d.note){S.editing=d.note;renderDiff();return}
 if('cancelnote' in d){S.editing=null;renderDiff();return}
 if(d.savenote){const v=$('noteBox').value.trim();if(v){const [f,r]=d.savenote.split(':').map(Number);S.notes.push({id:Date.now()+Math.random(),f,r,text:v})}S.editing=null;renderDiff();return}
 if(d.unnote){S.notes=S.notes.filter(x=>String(x.id)!==d.unnote);renderDiff();return}
 if('clearnotes' in d){S.notes=[];renderDiff();return}
 if('sendnotes' in d){t.disabled=true;const r=await act('fleet/tell',{run:S.run,n:S.n,text:notesText()},'Notes sent. The runner is back at work.');if(r.ok){S.notes=[];show('runner',S.run,S.n)}return}
 if(d.session){const r=await post('resume',{file:d.session});if(r.ok)show('chat');else chat.handle({kind:'notice',level:'warn',text:'That session could not be resumed while a turn is running.'});return}
});

/* ---------- composer ---------- */
const box=$('box');
function grow(){box.style.height='44px';box.style.height=Math.min(200,box.scrollHeight)+'px'}
async function send(kind){const text=box.value.trim();if(!text)return;const r=S.view==='runner'||S.view==='diff'?curRunner():null;
 if(r&&!r.gone&&!kind){const res=await act('fleet/tell',{run:S.run,n:S.n,text},'Sent. The runner is back at work.');
  if(res.ok){if(box.value.trim()===text){box.value='';grow()}if(S.view==='diff')show('runner',S.run,S.n)}return}
 box.value='';grow();
 if(kind){askNotify();const res=await post('fleet/start',{task:text,kind}).catch(e=>({ok:false,error:String(e)}));
  if(!res.ok){box.value=text;S.banner={ok:false,text:res.error||'could not start'};show('wall',S.run);return}S.banner=null;await pollFleet();show('wall',res.run);return}
 show('chat');const res=await post('send',{message:text}).catch(e=>({ok:false,error:String(e)}));
 if(res&&res.run){await pollFleet();show('wall',res.run)}else if(res&&res.error&&res.error!=='empty'){chat.handle({kind:'notice',level:'error',text:res.error})}}
$('sendBtn').onclick=()=>send();$('raceBtn').onclick=()=>send('race');$('sideBtn').onclick=()=>send('side');$('stopBtn').onclick=()=>post('stop',{});
box.onkeydown=e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();send('race')}else if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send()}};box.oninput=grow;
$('mode').onchange=e=>post('mode',{mode:e.target.value});
async function attach(file){if(!file)return;if(file.size>8*1024*1024){$('dockNote').textContent='files up to 8 MB can be attached';return}
 const data=await new Promise(res=>{const fr=new FileReader();fr.onload=()=>res(String(fr.result).split(',')[1]||'');fr.readAsDataURL(file)});
 const r=await post('upload',{name:file.name,data});if(r.ok){box.value=(box.value?box.value+' ':'')+'@'+r.path+' ';grow();box.focus();$('dockNote').textContent='attached '+file.name}else $('dockNote').textContent=r.error||'could not attach'}
$('attachBtn').onclick=()=>$('file').click();$('file').onchange=e=>{attach(e.target.files[0]);e.target.value=''};
const dock=$('dock');dock.ondragover=e=>{e.preventDefault();dock.classList.add('drag')};dock.ondragleave=()=>dock.classList.remove('drag');dock.ondrop=e=>{e.preventDefault();dock.classList.remove('drag');attach(e.dataTransfer.files[0])};

/* ---------- state ---------- */
function renderStatus(s){S.st=s;S.busy=!!s.busy;$('proj').textContent=s.project||'';$('proj').title=s.cwd||'';$('mode').value=s.mode;
 $('brain').textContent=`${s.provider}${s.model?' · '+s.model:''}`;$('meter').textContent=`context ${s.ctx||0}%`+(s.plan?' · on your plan':s.cost?` · $${s.cost.toFixed(3)}`:'');renderRail();dockFor();renderCounts()}
function notify(title,body){if(!document.hidden||!S.st.fleet||!S.st.fleet.notify||!('Notification' in window)||Notification.permission!=='granted')return;try{new Notification(title,{body,tag:title})}catch(e){}}
function askNotify(){if('Notification' in window&&Notification.permission==='default'&&S.st.fleet&&S.st.fleet.notify){try{Notification.requestPermission()}catch(e){}}}
async function pollFleet(){const f=await get('fleet').catch(()=>null);if(!f||!f.runs)return;
 for(const run of f.runs)for(const r of run.runners){if(r.gone)continue;const k=run.id+'/'+r.n,was=S.seen[k];
  if(was!==undefined&&was!==r.status){const onScreen=(S.view==='runner'||S.view==='diff')&&S.run===run.id&&S.n===r.n&&!document.hidden;
   if(r.status==='waiting'){say(`Runner ${r.n} needs you`);notify(`Runner ${r.n} needs you`,(r.waiting&&r.waiting.summary)||run.task)}
   else if(['done','failed','lost'].includes(r.status)){say(`Runner ${r.n}: ${WORD[r.status]}`);if(!run.runners.some(x=>!x.gone&&['queued','starting','working','waiting','checking'].includes(x.status)))notify(`${run.kind==='side'?'Side task':'Race'} finished`,run.task)}
   if(!onScreen&&['waiting','done','failed','lost'].includes(r.status))S.unread[k]=r.status}
  S.seen[k]=r.status}
 S.fleet=f;renderCounts();renderRail();if(S.view==='wall')renderWall();if(S.view==='runner'){renderRunner();pollRunner()}
 if(S.view==='diff'){const r=curRunner();if(!r||r.gone)renderDiff()}}
async function loadHist(){const q=$('hq').value.trim();const d=await get('sessions?q='+encodeURIComponent(q)).catch(()=>null);if(!d||!d.sessions)return;S.hist=d.sessions;
 $('hist').innerHTML=d.sessions.length?d.sessions.slice(0,q?20:8).map(s=>`<button class="item" data-session="${esc(s.file)}" title="${esc(s.snippet||s.title)}"><span class="t">${esc(s.title)}</span><small>${new Date(s.ts*1000).toLocaleDateString(undefined,{month:'short',day:'numeric'})}</small></button>`).join(''):`<div class="hint" style="padding:0 8px">${q?'Nothing matches.':'No saved sessions yet.'}</div>`}
let hqT;$('hq').oninput=()=>{clearTimeout(hqT);hqT=setTimeout(loadHist,200)};

/* ---------- palette, settings, help ---------- */
const pal=$('palette'),sheet=$('sheet');let pItems=[],pSel=0;
function palItems(){const it=[{label:'This session',run:()=>show('chat')}];
 for(const run of S.fleet.runs){it.push({label:(run.kind==='side'?'Side: ':'Race: ')+run.task,run:()=>show('wall',run.id)});for(const r of run.runners)if(!r.gone)it.push({label:`Runner ${r.n} · ${brain(r)} · ${WORD[r.status]}`,run:()=>show('runner',run.id,r.n)})}
 it.push({label:'Race the text in the box',hint:'Ctrl Enter',run:()=>send('race')},{label:'Side task from the text in the box',run:()=>send('side')},{label:'Stop this session’s turn',run:()=>post('stop',{})},{label:'Undo the last file change',run:()=>post('undo',{})},
  {label:'Settings',run:openSettings},{label:'Keyboard shortcuts and help',hint:'?',run:openHelp});
 for(const m of ['plan','ask','edits','yolo'])it.push({label:'Permission mode: '+m,run:()=>post('mode',{mode:m})});
 for(const c of (S.st.slash||[]))it.push({label:c,hint:'command',run:()=>{box.value=c+' ';box.focus();show(S.view)}});
 for(const s of S.hist)it.push({label:'Resume: '+s.title,hint:'history',run:()=>post('resume',{file:s.file}).then(()=>show('chat'))});return it}
function palRender(){const q=$('pq').value.toLowerCase().split(/\s+/).filter(Boolean);pItems=palItems().filter(i=>q.every(w=>i.label.toLowerCase().includes(w))).slice(0,40);pSel=Math.min(pSel,Math.max(0,pItems.length-1));
 $('plist').innerHTML=pItems.map((i,k)=>`<button class="item" role="option" data-p="${k}" aria-selected="${k===pSel}"><span class="t">${esc(i.label)}</span>${i.hint?`<small>${esc(i.hint)}</small>`:''}</button>`).join('')||'<div class="hint" style="padding:8px">Nothing matches.</div>';
 const s=$('plist').querySelector('[aria-selected=true]');if(s)s.scrollIntoView({block:'nearest'})}
function openPal(){pSel=0;$('pq').value='';pal.showModal();palRender();$('pq').focus()}
function palRun(k){const i=pItems[k];pal.close();if(i)i.run()}
$('pq').oninput=()=>{pSel=0;palRender()};$('pq').onkeydown=e=>{if(e.key==='ArrowDown'){pSel=Math.min(pItems.length-1,pSel+1);palRender();e.preventDefault()}else if(e.key==='ArrowUp'){pSel=Math.max(0,pSel-1);palRender();e.preventDefault()}else if(e.key==='Enter'){palRun(pSel);e.preventDefault()}};
$('plist').onclick=e=>{const b=e.target.closest('[data-p]');if(b)palRun(+b.dataset.p)};$('palBtn').onclick=openPal;
pal.addEventListener('click',e=>{if(e.target===pal)pal.close()});sheet.addEventListener('click',e=>{if(e.target===sheet)sheet.close()});
function openSettings(){const f=S.st.fleet||{},th=localStorage.getItem('chode-theme')||'auto';
 $('sheetBody').innerHTML=`<h2>Settings</h2>
 <label>Permission mode <select id="sMode">${['plan','ask','edits','yolo'].map(m=>`<option ${m===S.st.mode?'selected':''}>${m}</option>`).join('')}</select></label>
 <label>Appearance <select id="sTheme">${['auto','dark','light'].map(m=>`<option ${m===th?'selected':''}>${m}</option>`).join('')}</select></label>
 <label>Runners in a race <select id="sRun">${[1,2,3,4,5,6].map(m=>`<option ${m===f.runners?'selected':''}>${m}</option>`).join('')}</select></label>
 <label>Check to run in every runner’s copy <input type="text" id="sCheck" value="${esc(f.check||'')}" placeholder="e.g. pytest -q"></label>
 <label>Tell me when a runner needs me or a run finishes <input type="checkbox" id="sNote" ${f.notify?'checked':''}></label>
 <p class="hint">Everything else lives in one file you can read: <code>~/.chode/config.json</code>. This page talks only to CHODE on this computer and loads nothing from the internet. CHODE ${esc(VER)}.</p>
 <div style="text-align:right"><button class="primary" id="sClose">Done</button></div>`;
 sheet.showModal();$('sMode').onchange=e=>post('mode',{mode:e.target.value});$('sTheme').onchange=e=>setTheme(e.target.value);
 $('sRun').onchange=e=>post('config',{key:'fleet.runners',value:e.target.value});$('sCheck').onchange=e=>post('config',{key:'fleet.check',value:e.target.value});
 $('sNote').onchange=e=>{post('config',{key:'fleet.notify',value:e.target.checked});if(e.target.checked)askNotify()};$('sClose').onclick=()=>sheet.close()}
function openHelp(){$('sheetBody').innerHTML=`<h2>How the Deck works</h2><dl>
 <dt><kbd>Enter</kbd></dt><dd>Send to this session. <kbd>Shift Enter</kbd> starts a new line.</dd>
 <dt><kbd>Ctrl Enter</kbd></dt><dd>Race it: several brains try the task at once, each in its own copy of the project. Nothing touches your files until you press Keep.</dd>
 <dt><kbd>Ctrl K</kbd></dt><dd>Jump to any runner or past session, or run any command.</dd>
 <dt><kbd>Ctrl .</kbd></dt><dd>Stop this session’s turn.</dd>
 <dt><kbd>Esc</kbd></dt><dd>Back to this session.</dd>
 <dt><kbd>?</kbd></dt><dd>This sheet.</dd>
 <dt>Keep</dt><dd>Brings a runner’s changes into your project. If you edited the same lines meanwhile, nothing is written. Keep can be undone.</dd>
 <dt>Drop</dt><dd>Removes a runner’s copy. Its changes are parked for 14 days first.</dd>
 <dt>Notes</dt><dd>In a runner’s changes, click a line number to leave a note, then send them all back to the runner.</dd></dl>
 <div style="text-align:right;margin-top:12px"><button class="primary" id="sClose">Done</button></div>`;sheet.showModal();$('sClose').onclick=()=>sheet.close()}
$('setBtn').onclick=openSettings;$('menuBtn').onclick=()=>document.body.classList.toggle('menu');
function setTheme(v){localStorage.setItem('chode-theme',v);if(v==='auto')document.documentElement.removeAttribute('data-theme');else document.documentElement.dataset.theme=v;favN=-1;renderCounts()}
document.addEventListener('keydown',e=>{const typing=/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();pal.open?pal.close():openPal()}
 else if((e.ctrlKey||e.metaKey)&&e.key==='.'){e.preventDefault();post('stop',{})}
 else if(e.key==='?'&&!typing&&!pal.open&&!sheet.open){e.preventDefault();openHelp()}
 else if(e.key==='Escape'&&!pal.open&&!sheet.open&&S.view!=='chat'){show('chat');box.focus()}});

/* ---------- boot ---------- */
(function(){const th=localStorage.getItem('chode-theme');if(th&&th!=='auto')document.documentElement.dataset.theme=th})();
function handle(ev){if(ev.kind==='busy'){S.busy=ev.on;renderRail();dockFor();return}if(ev.kind==='status'){renderStatus(ev);return}if(ev.kind==='view'){show(ev.view,S.fleet.runs[0]&&S.fleet.runs[0].id);return}
 if(ev.kind==='todos')return;if(ev.kind==='permission'||ev.kind==='question'){say('This session needs you');notify('CHODE needs you',ev.question||`${ev.name||''} ${ev.describe||''}`)}
 chat.handle(ev);if(ev.kind==='permission'||ev.kind==='question'||ev.kind==='resolved')get('state').then(renderStatus).catch(()=>{})}
function boot(){get('state').then(s=>{$('dockNote').textContent='';renderStatus(s);(s.transcript||[]).forEach(e=>chat.handle(e));if(!(s.transcript||[]).length)chat.add(`<h1>What should we build?</h1><p>Type it below. <b>Send</b> does it here, asking before it changes anything. <b>Race</b> lets several brains try it at once in their own copies of ${esc(s.project||'your project')}, and you keep the best one.</p>`,'empty')}).catch(()=>{$('dockNote').textContent="Can't reach CHODE. Is it still running in its terminal? Trying again…";setTimeout(boot,1500)})}
boot();
const es=new EventSource(api('events'));es.onmessage=e=>{const em=$('chat').querySelector('.empty');const ev=JSON.parse(e.data);if(em&&['user','text_start','notice','permission'].includes(ev.kind))em.remove();handle(ev)};
es.onerror=()=>{$('dockNote').textContent='reconnecting to CHODE…'};es.onopen=()=>{$('dockNote').textContent=''};
pollFleet();loadHist();setInterval(()=>pollFleet(),1500);setInterval(()=>{if(S.view==='runner')pollRunner()},1000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden){pollFleet();if((S.view==='runner'||S.view==='diff')&&S.run&&S.n){delete S.unread[S.run+'/'+S.n];renderRail()}}});
box.focus();
</script></body></html>
"""
