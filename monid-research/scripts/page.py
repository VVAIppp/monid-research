"""Trusted templates only. All source text is escaped and never interpolated into JS."""
from html import escape
from pathlib import Path
from statistics import median
from runtime import edition, permalink
from datetime import datetime
from model import require, text

HERE = Path(__file__).resolve().parent
CSS = (HERE / "view.css").read_text("utf-8")
JS = (HERE / "view.js").read_text("utf-8")
MARKER = "<!--monid-research-local-->"


def e(s):
    return escape(str(s), quote=True)


def num(x):
    return "—" if x is None else f"{x:,}"


def readable(value, short=False):
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    if short:
        return dt.strftime("%Y.%m.%d")
    offset = dt.strftime("%z")
    zone = (" UTC" + offset[:3] + ":" + offset[3:]) if offset else "（时区待核）"
    return dt.strftime("%Y.%m.%d  %H:%M") + zone


def brief(data):
    allowed = {"title","summary","stamp","metrics","sections"}
    require(set(data) <= allowed, "摘要仅接受标题、摘要、时间、指标与章节。")
    parts, nav, metrics = [], [], []
    require(isinstance(data.get("sections"), list) and data["sections"])
    for i, item in enumerate(data["sections"], 1):
        require(isinstance(item, dict) and isinstance(item.get("paragraphs"), list) and item["paragraphs"])
        heading = text(item["heading"], 120)
        key = f"part-{i}"
        nav.append((key, text(item.get("label") or heading[:6], 32)))
        body = "".join(f"<p>{e(text(s,6000))}</p>" for s in item["paragraphs"])
        parts.append(f'<section id="{key}"><h2>{e(heading)}</h2>{body}</section>')
    for pair in data.get("metrics", ()):
        require(isinstance(pair, (list,tuple)) and len(pair) == 2)
        metrics.append((text(str(pair[0]), 32), text(pair[1], 50)))
    date = text(data.get("stamp") or "时间待核", 64)
    parts.append('<p class="muted">采集记录　' + e(date) + ' · 已检查页内跳转，未联网。</p>')
    return edition.page(title=text(data["title"], 120), lead=text(data["summary"], 1000), stamp=date,
                        kind="brief", nav=nav, metrics=metrics, sections="".join(parts),
                        extra_css=CSS, script=edition.NAV_JS, hash_nav=False, below=MARKER)


def external(url, label, cls):
    if not url:
        return ""
    return f'<a class="{cls}" rel="noreferrer noopener" target="_blank" href="{e(url)}">{label} ↗</a>'


def card(row):
    url, search, name = row["url"], row["search"], e(row["title"])
    qr = permalink.qr_svg(url or search)
    label = "扫码看原作" if url else "扫码搜标题"
    graphic = (f'<figure>{qr}<figcaption>{label}</figcaption></figure>' if qr
               else '<p class="muted">本机暂不能生成此二维码，请复制标题。</p>')
    links = (external(url, "原作", "work-direct") + external(search, "按标题搜", "find")
             + external(row["author"], "搜作者", "find-author"))
    stats = "".join(f"<div><dt>{k}</dt><dd>{num(v)}</dd></div>"
                    for k, v in zip(("赞","收藏","评论","分享"), row["stats"]))
    note = '<span class="tag">仅搜索</span>' if not url else ""
    if row["stats"][0] is None:
        note += '<span class="tag">缺赞数</span>'
    when = row["published"]
    date = "" if when == "时间待核" else f'<p class="muted">发表时间　{e(readable(when))}</p>'
    cue = ("标题与发表日期" if date else "标题和公开作者" if row["author"] else "完整标题")
    excerpt = e(row["excerpt"]) or f"未附正文。请用{cue}核对作品。"
    
    ref = row["ref"]
    return f"""<div class="evidence-item" id="{ref}" data-site="{row['site']}" data-evidence="{ref}">
    <div class="meta">{ref}　{row['site']}　{e(readable(row['published'], True))}　{note}</div>
    <details class="work"><summary><span class="work-title">{name}</span></summary>
    <div class="preview"><div><p>{excerpt}</p>{date}</div>{graphic}</div></details>
    <dl class="counts">{stats}</dl>
    <span class="links">{links}<button type="button" data-copy-title="{name}">复制标题</button></span></div>"""


def evidence(rows):
    choices = "".join(f'<option>{s}</option>' for s in dict.fromkeys(r["site"] for r in rows))
    return f"""<section id="evidence"><h2>检索证据</h2>
    <p>点标题展开摘要和二维码。筛选只改变下方列表，缺失值用横线表示。</p>
    <div class="filters"><label>平台<select id="evidence-site"><option value="">全部平台</option>{choices}</select></label>
    <label>查找<input type="search" id="evidence-query" placeholder="标题或编号"></label>
    <button type="button" id="reset">清除筛选</button><button type="button" hidden id="return-filter">还原上次筛选</button><span role="status" id="evidence-count"></span></div>
    <div id="cards">{''.join(map(card,rows))}</div></section>"""


def fees(ledger, rows, share):
    c = ledger
    p = c["pending"]
    missing = "待核笔数未知" if p is None else f"{p} 笔待核"
    extra = ""
    if c["calls"]:
        lines = "".join(f"<tr><th scope='row'>{e(name)}</th><td>{e(state)}</td><td>{num(n)}</td><td>{usd}</td></tr>"
                        for name,state,n,usd in c["calls"])
        extra = ('<div class="scroll"><table><thead><tr><th>检索</th><th>状态</th><th>返回条数</th><th>已报 USD</th>'
                 '</tr></thead><tbody>'+lines+'</tbody></table></div>')
    direct = sum(bool(r["url"]) for r in rows)
    alert = ('<p class="warn">已报金额与当前占用合计超出预算，停止新增查询并核对账单。</p>' if c["breach"] else "")
    privacy = ("分享副本已去掉限时分享入口、短链和作者检索。请另核正文是否适合分享。" if share
               else "仅供本地查看。限时作品入口与相应二维码请勿转发。")
    return f"""<section id="fees"><h2>费用与核验</h2>{alert}
    <p>所选批次的已报费用为 <b>{c['reported_usd']} USD</b>，{missing}。本次排版未发起查询。</p>
    <p class="muted">预算 {c['budget_usd']}　累计预留 {c['reserved_usd']}　当前占用 {c['held_usd']}（美元）。
    预留与已报分列，不相加。缺失金额留待对账。</p>{extra}
    <h3>离线检查</h3><p>已核对页内跳转与链接结构。{direct} 件有原作入口，{len(rows)-direct} 件仅提供搜索。
    未核验站外登录、时效或最终作品。打不开时请单独搜标题，再核对作者与日期。</p>
    <p class="muted">{privacy}</p></section>"""


def findings(d):
    rows, claim, ledger = d["rows"], d["claim"], d["ledger"]
    counts = "、".join(f"{k} {v} 条" for k,v in d["skipped"].items() if v) or "无剔除"
    notes = [f'<p>{e(d["scope"])}</p><p class="muted">采集时间　{e(d["stamp"])}。按平台与作品 ID 去重，重复项保留首条指标。{counts}。</p>']
    n = sum(x["stats"][0] is not None for x in rows)
    alerts = []
    missed = [c for c in ledger["calls"] if c[1] in ("失败","数据商请求未成功","FAILED","BLOCKED","ERROR")]
    empty = [c for c in ledger["calls"] if c[1] in ("返回空","未取得可用数据") or
             (c[1] in ("成功","COMPLETED","SUCCESS","OK") and c[2] == 0)]
    unknown = [c for c in ledger["calls"] if c[1] not in ("成功","COMPLETED","SUCCESS","OK","失败",
               "数据商请求未成功","FAILED","BLOCKED","ERROR","返回空","未取得可用数据","费用待核","等待账单")]
    if ledger["breach"]:
        alerts.append("超出预算，暂停新增并核账")
    if missed:
        site = next((s for s in (permalink.XHS,permalink.DY) if all(x[0].startswith(s) for x in missed)), "")
        alerts.append(f"{site} {len(missed)} 次请求未成功".strip())
    if empty:
        alerts.append(f"{len(empty)} 项未返回可用数据")
    if unknown:
        alerts.append(f"{len(unknown)} 项需复核运行状态")
    if ledger["pending"]:
        alerts.append(f"{ledger['pending']} 笔费用待核")
    if alerts:
        explain = "样本缺口不能说明没有需求。" if missed or empty or unknown else ""
        notes.append('<p class="warn">' + "，".join(alerts) + '。' + explain + '请核对<a href="#fees">调用记录</a>。</p>')
    if rows:
        maximum = max(sum(r["site"] == s for r in rows) for s in (permalink.XHS,permalink.DY))
        notes.append('<div class="distribution">')
        for site in dict.fromkeys(x["site"] for x in rows):
            part = [r for r in rows if r["site"] == site]
            likes = [r["stats"][0] for r in part if r["stats"][0] is not None]
            middle = num(median(likes)) if likes else "待核"
            notes.append(f'<div><b>{site} · {len(part)} 件</b><div class="bar"><div style="width:{100*len(part)/maximum:.3f}%"></div></div>'
                         f'<span>{len(likes)} 件有赞数，点赞中位数 {middle}</span></div>')
        notes.append('</div><p class="muted">条形长度按作品数相对本批最大组绘制。各平台单列，互动量不能证明销量或趋势。</p>')
    if claim:
        lead = claim["judgment"] + (("　" + "，".join(alerts) + "。") if alerts else "")
        refs = " ".join(f'<a class="cite" href="#{r["ref"]}">{r["ref"]} · {e(r["title"])}</a>' for r in claim["refs"])
        notes.append(f'<h3>判断依据</h3><p>{e(claim["reason"])}</p><p>{refs}</p>'
                     f'<h3>建议试验</h3><p>{e(claim["action"])}</p><h3>判断边界</h3><p>{e(claim["limit"])}</p>')
    elif rows:
        lead = f"保留 {len(rows)} 件作品，其中 {n} 件可比较点赞。"
        lead += "，".join(alerts)+"。" if alerts else "先核对样本覆盖，再选取值得深读的作品。"
        notes.append('<p>这是证据快照。尚未附研究判断，建议先按平台核对样本，再结合具体问题复核原作。</p>')
    else:
        lead = "没有可用作品。先核对检索状态与剔除原因，暂缓判断。" + ("，".join(alerts) + "。" if alerts else "")
    return lead, "".join(notes), n


def social(d):
    rows = d["rows"]
    lead, notes, n = findings(d)
    nav = [("analysis","样本与判断")]
    parts = ['<section id="analysis"><h2>样本与判断</h2>'+notes+'</section>']
    if rows:
        nav.append(("evidence","作品"))
        parts.append(evidence(rows))
    parts.append(fees(d["ledger"], rows, d["share"]))
    nav.append(("fees","费用与核验"))
    metrics = [(d["total"],"输入记录"),(len(rows),"去重后作品"),(n,"有点赞数据"),(sum(not x["url"] for x in rows),"仅搜索")]
    html = edition.page(title=d["title"], lead=lead, stamp=d["stamp"], metrics=metrics,
                        eyebrow=("分享副本" if d["share"] else "本地研究") + f" · {len(rows)} 件作品",
                        sections="".join(parts), nav=nav, primary=("#analysis","看判断依据" if d["claim"] else "看样本范围"),
                        secondary=("#evidence","查作品") if rows else ("#fees","核对费用"),
                        script=JS, extra_css=CSS, below=MARKER)
    html = html.replace("<time>"+e(edition.stamp_text(d["stamp"]))+"</time>",
                        "<time>"+e(readable(d["stamp"]))+"</time>", 1)
    return html.replace("</h1>", "</h1><div class=\"muted\">" + e("、".join(dict.fromkeys(r["site"] for r in rows)) or "无有效样本") + "</div>", 1)
