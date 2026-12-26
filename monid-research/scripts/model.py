"""Narrow adapter for curated summaries and flat, single-batch social snapshots."""
from collections import Counter
import re
from datetime import datetime
from decimal import Decimal
from runtime import audit_html, permalink, valid_id, original
import unicodedata
from journal import money


class Invalid(ValueError):
    pass


def require(condition, message="输入结构不符，请按「报告接口」检查字段。"):
    if not condition:
        raise Invalid(message)


def text(x, size=500, optional=False):
    if optional and (x is None or x == ""):
        return ""
    require(isinstance(x, str) and x.strip() and len(x) <= size, "文字为空、类型不符或过长。")
    s = " ".join(x.split())
    test = unicodedata.normalize("NFKC", audit_html._decode(s))
    test = re.sub(r"[\u200b-\u200f\ufeff]", "", test)
    require(not (audit_html.SECRET.search(test) or audit_html.X_SIGN.search(test) or re.search(
        r"(?i)(?:密码|口令|密钥|令牌|验证码|身份证(?:号码?)?|登录凭据|私信(?:内容)?|银行卡号|"
        r"API\s*密钥|passphrase|passwd|pwd|api[-_ ]?key|access[-_ ]?key|credential|secret|password|token|cookie)"
        r"\s*(?:[:=]|是|为|\s)\s*\S|(?<!\d)(?:\+?86[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4}(?!\d)|"
        r"https?://|www\.|\b[\w.+-]+@[\w.-]+\.\w+|(?<!\d)1[3-9]\d{9}(?!\d)|"
        r"(微信号?|vx|qq|手机|电话|wechat)[:：\s]*[\w-]{5,}|[＠@][^\s，。]+|"
        r"(?i:access[_-]?token|xsec[_-]?source|private_key|authorization|bearer)\s*[:= ]|"
        r"[\x00-\x1f\u202a-\u202e\u2066-\u2069]", test)),
        "含疑似联系方式、网址、凭据或控制字符。先在内存中脱敏。")
    return s


def count(value):
    if type(value) is int and 0 <= value < 10**18:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,18}", value):
        return int(value)
    return None


def stamp(x):
    if not x or x == "时间待核":
        return "时间待核"
    val = text(x, 45)
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
    except ValueError:
        return "时间待核"
    return val if dt.tzinfo is not None else val + "（时区待核）"


def amount(x):
    if x is None:
        return "待核"
    try:
        return str(money(x))
    except ValueError:
        raise Invalid("请核对美元金额。") from None


def ledger(data):
    require(isinstance(data, dict))
    calls = data.get("calls", [])
    require(isinstance(calls, list))
    clean = []
    for c in calls:
        require(isinstance(c, dict))
        name = text(c.get("name") or c.get("code") or "未命名", 110)
        state = text(c.get("status") or "状态待核", 80)
        clean.append((name, state, count(c.get("items")), amount(c.get("usd"))))
    result = {k: amount(data.get(k)) for k in ("reported_usd", "budget_usd", "reserved_usd", "held_usd")}
    reported = result["reported_usd"]
    known = sum((Decimal(c[3]) for c in clean if c[3] != "待核"), Decimal(0))
    if reported != "待核":
        require(known <= Decimal(reported), "逐笔金额大于已报合计，请核对批次。")
        if clean and all(c[3] != "待核" for c in clean):
            require(known == Decimal(reported), "合计与完整明细不符，请核对范围。")
    pending = count(data.get("pending"))
    if pending is not None:
        require(pending >= sum(c[3] == "待核" for c in clean), "费用待核数与明细冲突。")
    cap, hold = result["budget_usd"], result["held_usd"]
    floor = Decimal(reported) if reported != "待核" else known
    if hold != "待核":
        floor += Decimal(hold)
    # Preserve contradictory historical facts and flag the breach. Never present the remaining amount as spendable.
    breach = cap != "待核" and floor > Decimal(cap)
    result.update(calls=clean, pending=pending, breach=breach)
    return result


def snapshot(data, share=False):
    require(set(data) <= {"title", "stamp", "scope", "analysis", "ledger", "posts"},
            "社媒与摘要字段混用或含未知章节。保留原资料，按接口拆分。")
    raw = data["posts"]
    require(isinstance(raw, list))
    groups, blocked = {}, set()
    skipped = Counter()
    for row in raw:
        require(isinstance(row, dict))
        site = row.get("platform")
        require(site in (permalink.XHS, permalink.DY), "非双平台作品请走统计摘要或对应适配器。")
        pid = str(row.get("id") or "").strip()
        key = site, pid
        if not valid_id(site, pid, row):
            skipped["标识无效"] += 1
            continue
        if (any(row.get(k) not in (None, False, 0, "0", "false", "False") for k in ("is_deleted", "is_private"))
                or row.get("comment_id") or row.get("cid") or "is_reply" in row):
            blocked.add(key)
        groups.setdefault(key, []).append(row)
    rows = {}
    for key, group in groups.items():
        site, pid = key
        conflict = any(len({str(r[k]) for r in group if r.get(k)}) > 1 for k in ("author_id","uid","sec_uid"))
        if key in blocked or conflict:
            skipped["不可见或归属冲突"] += len(group)
            continue
        # First observation wins for metrics, even if zero. No adding or borrowing across observations.
        first = group[0]
        title = text(first.get("title") or "", 300, True)
        query = permalink.search(site, title)
        if not query:
            skipped["缺有效标题"] += len(group)
            continue
        skipped["重复"] += len(group)-1
        destinations = {url for r in group if (url := original(r, site, pid, share))}
        url = next(iter(destinations)) if len(destinations) == 1 else ""
        by = ""
        if not share:
            authors = []
            for item in group:
                name = item.get("author") if isinstance(item, permalink.Post) else item.get("public_author")
                try:
                    name = text(name, 48, True)
                except Invalid:
                    name = ""
                authors.append(permalink.Post({**item, "author": name}))
            by = permalink.author_searches(authors, clean=lambda name: name).get(key, "")
        # This key participates in revision guards even when both works have identical visible metadata.
        # Only the opaque digest is embedded in the document. A sequence number is not an identity.
        rows[key] = dict(ref=f"S{len(rows)+1:03}", site=site, work_id=pid, title=title, url=url, search=query,
                         author=by, published=stamp(first.get("published_at")),
                         excerpt=text(first.get("excerpt"), 1200, True),
                         stats=[count(first.get(k)) for k in ("likes","saves","comments_count","shares")])
    analysis = data.get("analysis")
    claim = None
    if analysis is not None:
        require(isinstance(analysis, dict) and set(analysis) == {"judgment","refs","reason","action","limit"})
        refs = analysis.get("refs")
        require(isinstance(refs, list) and refs, "判断须有作品引用。")
        evidence = []
        for ref in refs:
            require(isinstance(ref, (list,tuple)) and len(ref) == 2 and all(isinstance(x,str) for x in ref)
                    and tuple(ref) in rows, "证据未匹配本批平台及作品 ID。")
            evidence.append(rows[tuple(ref)])
        claim = {k: text(analysis.get(k), 240 if k == "judgment" else 1600)
                 for k in ("judgment","reason","action","limit")}
        claim["refs"] = evidence
    return dict(title=text(data["title"], 120), scope=text(data.get("scope") or "样本范围待核", 300),
                stamp=stamp(data.get("stamp")), claim=claim, ledger=ledger(data.get("ledger", {})),
                rows=list(rows.values()), total=len(raw), skipped=skipped, share=share)

