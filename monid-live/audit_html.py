"""离线核对 Monid 网页中的静态链接。不会请求网络、执行脚本或解码图片。"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit


XHS = "小红书"
DY = "抖音"
X_HOSTS = {"xiaohongshu.com", "www.xiaohongshu.com", "m.xiaohongshu.com"}
D_HOSTS = {"douyin.com", "www.douyin.com", "iesdouyin.com", "www.iesdouyin.com"}
SHORT = {"xhslink.com": XHS, "xhslink.cn": XHS, "v.douyin.com": DY}
X_NOTE = re.compile(r"/(?:explore|discovery/item|search_result|note|user/profile/[^/]+)/([^/]+)/?")
D_POST = re.compile(r"/(?:share/)?(?:video|note)/([0-9]{1,24})/?")
SECRET = re.compile(
    r"(?i)monid_live_|(?:^|[^\w])(?:sk-[a-z0-9_-]{12,}|bearer\s+[a-z0-9_./+-]+|"
    r"(?:authorization|(?:x[-_])?api[-_]?key|token|auth|password|cookie|session(?:_?id)?|sid_tt|"
    r"(?:web|user)[_-]?session|(?:(?:access|refresh|auth|id|ms|sec)[-_]?)token|"
    r"(?:app|client)[-_]?secret|secret|signature|x-amz-signature)[\"']?\s*[:=])")
X_SIGN = re.compile(r"(?i)\bxsec[_-]?token[\"']?\s*[:=]")
BAD = re.compile(r"[\x00-\x20\x7f\\]")
COUNT_KEYS = ("original", "unique_original", "search", "author_search", "alternate", "fallback")


def _decode(text):
    for _ in range(3):
        decoded = unquote(unescape(text))
        if decoded == text:
            break
        text = decoded
    return text


def _clean_search(text):
    return bool(text.strip() and text.strip() not in {".", ".."} and
                not re.search(r"[\x00-\x1f\x7f]", text))


class _Targets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.targets = {}
        self.duplicate = []

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        for key in {data.get("id"), data.get("name") if tag == "a" else None} - {None, ""}:
            if key in self.targets:
                self.duplicate.append(self.getpos()[0])
            self.targets[key] = tag


class _Page(_Targets):
    def __init__(self):
        super().__init__()
        self.errors, self.warnings = [], []
        self.links = []
        self.dialog = ""
        self.counts = Counter(hrefs=0, anchors=0, local_files=0, other_https=0, dialogs=0)
        self.sites = {s: Counter({k: 0 for k in COUNT_KEYS}) for s in (XHS, DY)}
        self.originals = {s: set() for s in self.sites}
        self.dialog_originals = set()

    def issue(self, message, line=None, *, warn=False):
        # 只能回显静态文字和行号，禁止拼接原始 URL、参数、正文、文件路径、异常消息。
        (self.warnings if warn else self.errors).append(f"第 {line or self.getpos()[0]} 行 · {message}")

    def scan(self, text):
        if not text or text.startswith("data:image/png;base64,"):
            return
        text = _decode(text)
        if SECRET.search(text) or X_SIGN.search(text):
            self.issue("发现疑似凭据或不应公开的签名。")

    handle_data = scan
    handle_comment = scan

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        data = dict(attrs)
        if tag == "dialog":
            self.dialog = data.get("id") or ""
            self.counts["dialogs"] += 1
        if tag == "base" and "href" in data:
            self.issue("base 会改变本地跳转目标，请使用显式地址。")
        if len([k for k, _ in attrs if k == "href"]) > 1:
            self.issue("元素含有重复的 href 属性。")
        for name, value in attrs:
            if name == "href":
                self.counts["hrefs"] += 1
                self.links.append((self.getpos()[0], value or "", tag, data, self.dialog))
            else:
                self.scan(value)
        if tag == "a" and "href" not in data and not (data.get("name") or data.get("id")):
            self.issue("链接缺少 href。")

    def handle_endtag(self, tag):
        if tag == "dialog":
            self.dialog = ""

    def local(self, root, cache, url, line, classes):
        path = unquote(url.path)
        fragment = unquote(url.fragment)
        targets = self.targets
        if path:
            if (path.startswith(("/", "\\")) or "\\" in path or ":" in path or "\x00" in path
                    or ".." in path.split("/") or Path(path).suffix.lower() not in
                    {".html", ".htm", ".pdf", ".csv", ".json", ".md", ".xlsx", ".txt", ".png", ".jpg"}):
                self.issue("本地链接的路径或文件类型不安全。", line)
                return
            file = (root / path).resolve()
            if not file.is_relative_to(root) or not file.is_file():
                self.issue("本地目标文件不存在或超出交付目录。", line)
                return
            self.counts["local_files"] += 1
            if not fragment or file.suffix.lower() not in {".html", ".htm"}:
                return
            if file not in cache:
                other = _Targets()
                other.feed(file.read_text("utf-8-sig"))
                other.close()
                cache[file] = other.targets
            targets = cache[file]
        if not fragment or fragment not in targets:
            self.issue("缺少锚点或找不到对应的页内目标。", line)
        elif "peek" in classes and targets[fragment] != "dialog":
            self.issue("作品卡入口没有指向对话框。", line)
        else:
            self.counts["anchors"] += 1

    def check(self, item, root, cache):
        line, value, tag, data, dialog = item
        classes = set((data.get("class") or "").split())
        if not value or BAD.search(value) or value.startswith("//"):
            self.issue("空地址或不安全的 href 格式。", line)
            return
        url = urlsplit(value)
        host, path = url.netloc.lower(), url.path
        decoded = _decode(value)
        signed = X_SIGN.search(decoded)
        if SECRET.search(decoded):
            self.issue("链接包含疑似凭据，已隐藏。", line)
            return
        if signed and (host not in X_HOSTS or not X_NOTE.fullmatch(path) or tag not in ("a", "area")):
            self.issue("笔记签名出现在不允许的位置。", line)
            return
        if not (url.scheme or host):
            self.local(root, cache, url, line, classes)
            return
        if (url.scheme != "https" or not host or host.startswith(".") or ".." in host
                or not re.fullmatch(r"[a-z0-9.-]+", host)):
            self.issue("外部地址应为 HTTPS，域名不得含用户信息或端口。", line)
            return
        params = parse_qs(url.query.replace("+", "%2B"), keep_blank_values=True, max_num_fields=100)
        if (data.get("target") or "").lower() == "_blank" and not (
                {"noreferrer", "noopener"} & set((data.get("rel") or "").lower().split())):
            self.issue("新窗口链接建议添加 noreferrer noopener。", line, warn=True)
        pid, site, kind = "", None, "original"
        if host in SHORT:
            site = SHORT[host]
            pattern = r"/(?:[a-zA-Z]/)?[\w-]{5,80}/?" if site == XHS else r"/[\w-]{5,80}/?"
            if (not re.fullmatch(pattern, path, re.ASCII) or
                    path.strip("/").lower() in {"redirect", "login", "oauth", "callback", "authorize", "signin"}):
                self.issue("平台短链格式异常。", line)
                return
            pid = host + path.rstrip("/")
        elif host in X_HOSTS:
            site = XHS
            note = X_NOTE.fullmatch(path)
            if note:
                pid = note[1]
                tokens = params.get("xsec_token", [])
                if (len(tokens) != 1 or not re.fullmatch(r"[a-zA-Z0-9_+./~-]{1,1024}={0,3}", tokens[0])
                        or tokens[0].lower() in {"null", "none", "undefined"}):
                    self.issue("小红书原作缺少合法签名，请恢复采集时的分享地址或改用站内搜。", line)
                    return
                if not re.fullmatch(r"[a-fA-F0-9]{24}", pid):
                    self.issue("小红书笔记 ID 格式异常。", line)
                    return
                if (len(params.get("xsec_source", [])) > 1 or X_SIGN.search(_decode(url.fragment))
                        or any(k.lower().replace("_", "") == "xsectoken" and k != "xsec_token" for k in params)):
                    self.issue("小红书分享参数重复或位置错误。", line)
                    return
            elif path.rstrip("/") == "/search_result":
                words = params.get("keyword", [])
                if len(words) != 1 or not _clean_search(words[0]):
                    self.issue("小红书站内搜缺少有效关键词。", line)
                    return
                kind = "search"
            elif re.fullmatch(r"/user/profile/[a-zA-Z0-9_-]+/?", path) or path in ("", "/", "/explore"):
                kind = "other"
            else:
                self.issue("无法识别小红书入口路径。", line)
                return
        elif host in D_HOSTS:
            site = DY
            post = D_POST.fullmatch(path)
            if post:
                pid = post[1]
            elif path.startswith("/search/") and _clean_search(unquote(path[8:])):
                kind = "search"
            elif re.fullmatch(r"/user/[a-zA-Z0-9_-]+/?", path) or path in ("", "/"):
                kind = "other"
            else:
                self.issue("抖音作品、主页或站内搜路径异常。", line)
                return
        elif re.search(r"xiaohongshu|douyin|xhslink", host):
            self.issue("疑似仿冒或不受支持的平台域名。", line)
            return
        else:
            kind = "other"
        if classes & {"work-direct", "open-original", "alt"} and kind != "original":
            self.issue("原作入口没有指向作品。", line)
            return
        if classes & {"find", "find-author", "go-search"} and kind != "search":
            self.issue("站内搜入口未指向搜索页。", line)
            return
        if kind == "other":
            self.counts["other_https"] += 1
            return
        if kind == "original":
            if dialog.startswith("post-") and host not in SHORT and pid != dialog[5:]:
                self.issue("卡片与原作 ID 不一致。", line)
                return
            if "alt" in classes:
                kind = "alternate"
            else:
                self.originals[site].add(pid)
                if dialog:
                    self.dialog_originals.add(dialog)
        elif "find-author" in classes:
            kind = "author_search"
        self.sites[site][kind] += 1

    def result(self, root):
        cache = {}
        for line in self.duplicate:
            self.issue("页内目标 ID 重复。", line)
        for item in self.links:
            try:
                self.check(item, root, cache)
            except (ValueError, OSError, RuntimeError, AssertionError):
                self.issue("链接或目标页面无法安全解析。", item[0])
        for site, counts in self.sites.items():
            counts["unique_original"] = len(self.originals[site])
            counts["fallback"] = counts["search"] + counts["author_search"] + counts["alternate"]
            if counts["original"] and not counts["search"]:
                self.warnings.append(site + "原作缺少按标题或关键词搜索的备选入口。")
            self.counts.update(counts)
        for key, tag in self.targets.items():
            if tag == "dialog" and key.startswith("post-") and key not in self.dialog_originals:
                self.warnings.append("有作品卡未找到有效原作入口，请确认是否只提供备选搜索。")
                break
        return {"ok": not self.errors, "errors": self.errors, "warnings": self.warnings,
                "counts": dict(self.counts), "by_platform": {s: dict(v) for s, v in self.sites.items()},
                "browser_verified": False,
                "scope": "仅检查静态 HTML 结构。未验证浏览器可达性、登录状态、签名有效期、动态脚本或二维码。"
                         "original 按有效入口计，unique_original 按平台和作品 ID 或短链去重。"
                         "fallback 含作品搜索、作者搜索和备用分享页。"}
 

def audit(path):
    """读本地网页并返回可序列化的统计对象。结果不包含 URL、参数值或页面原文。"""
    page = _Page()
    try:
        target = Path(path).resolve()
        content = target.read_text("utf-8-sig")
        if not content.strip():
            page.errors.append("页面为空。")
        page.feed(content)
        page.close()
        return page.result(target.parent)
    except (ValueError, OSError, RuntimeError, AssertionError):
        page = _Page()
        page.errors.append("网页不可读或格式异常，请检查文件与 UTF-8 编码。")
        return page.result(Path("."))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="离线核查 HTML 原作、搜索入口、凭据和页内锚点。")
    parser.add_argument("path", type=Path)
    result = audit(parser.parse_args().path)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["ok"] else 1)
