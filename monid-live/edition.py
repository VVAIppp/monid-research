"""Single-file offline layout. Only trusted renderers supply markup, CSS or JS."""
import base64,hashlib,re
from datetime import datetime
from html import escape
from pathlib import Path
STYLE=Path(__file__).with_suffix(".css").read_text(encoding="utf8")
MARK="""<svg viewBox="0 0 32 32" aria-hidden="true" width="28" height="28" fill="none">
<g stroke="currentColor" stroke-width="2.5" stroke-linecap="round">
<path d="M3 18.6 A13.3 13.3 0 1 1 25.6 25"/><path d="M7.4 20.2 A9.6 9.6 0 1 1 21.8 23.6"/><path d="M12 20.5 A5.9 5.9 0 1 1 18.5 21.1"/><path d="M16 15.7V29"/></g></svg>"""
ARROW='<svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" fill="none"><path d="M3 8h10m-4-4 4 4-4 4" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"/></svg>'
def enc(x):return escape(str(x),quote=True)
def stamp_text(value):
    try:return datetime.fromisoformat(str(value).replace('Z','+00:00')).strftime("%Y.%m.%d")
    except (ValueError,TypeError):return str(value or "")[:45]

def sculpture():
    loops=[]
    for i in range(58):
        t=i/57
        loops.append(f'<ellipse cx="{315+43*t:.2f}" cy="207" rx="{91+50*t:.2f}" ry="{168-20*t:.2f}" transform="rotate({-51+129*t:.2f} 310 204)" stroke="url(#fil)" stroke-width="1.55"/>')
    return '''<svg class="object" role="presentation" viewBox="0 0 620 420" fill="none" aria-hidden="true">
<defs><linearGradient id="fil" x1="0" y1="0" x2=".8" y2="1">
<stop stop-color="#c8e0fe"/><stop offset=".22" stop-color="#3979e5"/><stop offset=".44" stop-color="#5941be"/>
<stop offset=".72" stop-color="#54c6f8"/><stop offset="1" stop-color="#6a87e6"/></linearGradient>
<radialGradient id="shadow"><stop stop-color="#46649e" stop-opacity=".18"/><stop offset="1" stop-color="#838aa0" stop-opacity="0"/></radialGradient></defs>
<ellipse cx="328" cy="390" rx="190" ry="16" fill="url(#shadow)"/>'''+"".join(loops)+"</svg>"

NAV_JS="""(()=>{const links=[...document.querySelectorAll('.mast nav a[href^="#"]')];
const items=links.map(a=>[a,document.getElementById(a.hash.slice(1))]).filter(e=>e[1]);
let busy=false;
function update(){busy=false;const top=window.scrollY, max=document.documentElement.scrollHeight-innerHeight;
const active=top>=max-3?items.at(-1):items.filter(([,el])=>el.getBoundingClientRect().top<=145).at(-1);
for(const [a] of items){if(active&&active[0]===a)a.setAttribute('aria-current','location');else a.removeAttribute('aria-current')}
const prog=document.getElementById('reading');if(prog)prog.style.transform='scaleX('+Math.min(1,top/Math.max(1,max))+')'}
function queue(){if(!busy){busy=true;requestAnimationFrame(update)}}
addEventListener('scroll',queue,{passive:true});addEventListener('resize',queue);document.addEventListener('toggle',queue,true);queue()})();"""

def page(*,title,lead,metrics,stamp,sections,nav,script='',extra_css='',kind='research',
         eyebrow='',primary=None,secondary=None,cover=None,caption='',footer='',brand="Monid 研究室",
         headline=None,above='',below='',hash_nav=True):
    """Text arguments are escaped. Sections, above, below and code must be trusted."""
    assert kind in ("research","christmas","library","brief")
    script=script.replace("\r\n","\n").replace("\r","\n")
    if script and hash_nav:script=script.rstrip()+"\n"+NAV_JS
    digest=base64.b64encode(hashlib.sha256(script.encode()).digest()).decode("ascii")
    csp=("default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src " +
         ("'sha256-"+digest+"'" if script else "'none'") +"; base-uri 'none'; form-action 'none'; object-src 'none'")
    date=stamp_text(stamp)
    def link(href,label,cls=""):
        if not re.fullmatch(r"(?:#[\w\-]+|[\w\-. ]+\.html(?:#[\w\-]+)?)",href):
            raise ValueError("链接需指向页内或同目录网页。")
        return f'<a class="{enc(cls)}" href="{enc(href)}">{enc(label)}'+(ARROW if cls in ("primary","more") else "")+'</a>'
    nav_html="".join(link(item if ".html" in item else "#"+item,label) for item,label in nav)
    hero_art=""
    if cover is not None:
        if not isinstance(cover,bytes) or not cover.startswith(b'\x89PNG\r\n\x1a\n'):raise ValueError('cover expects PNG bytes')
        hero_art='<img alt="'+enc(caption)+'" src="data:image/png;base64,'+base64.b64encode(cover).decode('ascii')+'">'
    elif kind!="library": hero_art=sculpture()
    heading=enc(title)
    if headline:heading=''.join(f'<span>{enc(line)}</span>' for line in headline)
    if not primary and nav:primary=("#"+nav[0][0], "查看分析")
    acts=link(*primary,cls="primary") if primary else ''
    if secondary:acts+=link(*secondary,cls="more")
    stats=''.join(f'<div><dt>{enc(label)}</dt><dd>{enc(value)}</dd></div>' for value,label in metrics)
    if stats:stats='<dl class="hero-stats" aria-label="本轮概要">'+stats+'</dl>'
    sub=eyebrow or "研究摘要"
    artblock='<figure class="cover">'+hero_art+('<figcaption>'+enc(caption)+'</figcaption>' if caption else '')+'</figure>' if hero_art else ''
    html=f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="referrer" content="no-referrer"><meta name="color-scheme" content="light">
<title>{enc(title)} · {enc(brand)}</title><style>{STYLE}
{extra_css}</style></head><body class="{kind}" id="top">
<div class="mast"><div class="shell top-line"><a class="brand" href="#top">{MARK}<span>{enc(brand)}</span></a>
<nav aria-label="报告章节">{nav_html}</nav></div><div id="reading"></div></div>
<header class="headline"><div class="shell hero"><div class="intro">
<div class="kicker"><b>{enc(sub)}</b><time>{enc(date)}</time></div><h1>{heading}</h1>
<p>{enc(lead)}</p><div class="actions">{acts}</div></div>{artblock}</div></header>
<main class="shell">{stats}{above}{sections}</main>
<footer class="shell"><span>{enc(footer or "数据来自 Monid · 采集时的快照，打开网页不会重新取数。")}</span><a href="#top">返回顶部 ↑</a></footer>
{below}"""
    if script:html+='<script>'+script+'</script>'
    return html+'</body></html>'

