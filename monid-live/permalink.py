"""Offline, per-observation links. No network resolution, history, or persistent tokens."""
from __future__ import annotations

import re
import sys
from functools import lru_cache
from html import unescape
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit


XHS = "小红书"
DY = "抖音"
_XHS_HOSTS = {"www.xiaohongshu.com", "xiaohongshu.com", "m.xiaohongshu.com"}
_DY_HOSTS = {"www.douyin.com", "douyin.com", "www.iesdouyin.com", "iesdouyin.com"}
_SHORT = {XHS: {"xhslink.com", "xhslink.cn", "www.xhslink.com", "www.xhslink.cn"}, DY: {"v.douyin.com"}}
_FIELDS = ("share_url", "shareUrl", "note_url", "noteLink", "url", "short_url", "shortUrl", "share_link",
           "web_url", "webUrl", "shareUrlLink", "item_url", "itemUrl", "share_link_url", "share_url_link",
           "note_share_url", "noteShareUrl", "link", "long_url", "longUrl", "share_url_v2", "shareUrlV2",
           "shareLink", "noteUrl")
_GROUPS = ("share_info", "shareInfo", "share", "share_data", "shareData", "share_config", "shareConfig")
SHARE_KEYS = _FIELDS + _GROUPS + ("xsec_token", "xsecToken", "xsec_source", "xsecSource")
ITEM_KEYS = ("note_id", "noteId", "aweme_id", "awemeId", "video_id", "item_id", "itemId", "id")
_CREDENTIAL = re.compile(r"(?i)monid_live_|(?:^|[^a-z])(?:sk-|bearer|authorization|sessionid|cookie|api_key|access_token|refresh_token)")


class Post(dict):
    """A normal dict for JSON. Private attributes are never exported as dict keys."""

    __slots__ = ("_open",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._open = (0, "")

    def prefer(self, choice):
        if choice[0] > self._open[0]:
            self._open = choice


class _Wrapped(dict):
    """Keep each wrapper's share fields together until the row has a known ID."""
    __slots__ = ("layers",)


def wrap(outer, inner, merged, *, conflict):
    if conflict:
        return merged
    layers = outer.layers if isinstance(outer, _Wrapped) else (outer,)
    # An empty or unsigned URL in a nested card cannot erase an outer share URL.
    row = _Wrapped(merged)
    row.layers = (*layers, inner)
    return row


def _scopes(source):
    """Visit only explicit share groups on the item, never arbitrary descendants."""
    for row in source.layers if isinstance(source, _Wrapped) else (source,):
        yield row, row
        for key in _GROUPS:
            nested = row.get(key)
            if isinstance(nested, dict):
                yield row, nested
            elif isinstance(nested, str):
                yield row, {"url": nested}


def _matches(row, pid):
    return all(str(row[k]).strip() == pid for k in ITEM_KEYS if row.get(k) not in (None, ""))


def _resource(site, raw):
    """Read only a single-resource official URL, without copying query values."""
    if not isinstance(raw, str) or len(raw) > 8192 or re.search(r"[\s\\\x00-\x1f\x7f]", raw):
        return None
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return None
    hosts = _XHS_HOSTS if site == XHS else _DY_HOSTS
    if parsed.scheme != "https" or parsed.netloc.lower() not in hosts:
        return None
    pattern = (r"/(?:explore|discovery/item)/([0-9a-fA-F]{24})/?" if site == XHS
               else r"/(?:share/)?(?:video|note)/([0-9]{1,24})/?")
    match = re.fullmatch(pattern, parsed.path)
    if match:
        return match[1], "note" if "/note/" in parsed.path else "video"


def reference(source, site, pid=None):
    """For flat results lacking a work ID, infer it only from unambiguous full URLs."""
    refs = []
    for owner, info in _scopes(source):
        for key in _FIELDS:
            ref = _resource(site, info.get(key))
            if (ref and (not pid or pid == ref[0]) and _matches(owner, ref[0])
                    and _matches(info, ref[0])):
                refs.append(ref)
    if not refs or len({ref[0] for ref in refs}) != 1:
        return None, None
    return refs[0][0], "note" if any(kind == "note" for _, kind in refs) else "video"


def _valid_id(site, pid):
    return bool(isinstance(pid, str) and
                ((site == XHS and re.fullmatch(r"[a-fA-F0-9]{24}", pid))
                 or (site == DY and re.fullmatch(r"[0-9]{1,24}", pid))))


def _clean_share_value(token):
    return (isinstance(token, str) and bool(re.fullmatch(r"[A-Za-z0-9_+./~-]{1,1024}={0,3}", token))
            and token.lower() not in ("null", "none", "undefined")
            and not _CREDENTIAL.search(token))


def _xhs_query(token, source=""):
    if not _clean_share_value(token):
        return ""
    params = {"xsec_token": token}
    if isinstance(source, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", source) and not _CREDENTIAL.search(source):
        params["xsec_source"] = source
    return "?" + urlencode(params, quote_via=quote)


def _checked(site, pid, raw):
    """Allow only HTTPS, exact hosts, single-resource paths, validated routing parameters."""
    if not isinstance(raw, str) or len(raw) > 8192 or re.search(r"[\s\\\x00-\x1f\x7f]", raw):
        return 0, ""
    try:
        parsed = urlsplit(unescape(raw))
        # Exact authority also excludes userinfo, explicit ports and look-alike domains.
        host = parsed.netloc.lower()
        path = parsed.path
        if parsed.scheme != "https" or not path or not _valid_id(site, pid):
            return 0, ""
        base = "https://" + host + path
        if host in _SHORT[site]:
            pattern = r"/(?:[a-zA-Z]/)?[a-zA-Z0-9_-]{5,80}/?" if site == XHS else r"/[a-zA-Z0-9_-]{5,80}/?"
            if (re.fullmatch(pattern, path) and not _CREDENTIAL.search(path)
                    and path.strip("/").lower() not in {"redirect", "authorize", "oauth", "login", "signin", "callback"}):
                return 2, base
            return 0, ""
        if site == DY and host in _DY_HOSTS and re.fullmatch(r"/(?:share/)?(?:video|note)/" + pid + r"/?", path):
            return (3 if "/share/" in path else 1), base
        if (site != XHS or host not in _XHS_HOSTS
                or not re.fullmatch(r"/(?:explore|discovery/item)/" + pid + r"/?", path)):
            return 0, ""
        # A plus sign in a signed value is data. Never propagate other query fields.
        values = {}
        for key, value in parse_qsl(parsed.query.replace("+", "%2B"), keep_blank_values=True, max_num_fields=50):
            if key in ("xsec_token", "xsec_source"):
                if key in values:
                    return 0, ""
                values[key] = value
        query = _xhs_query(values.get("xsec_token"), values.get("xsec_source"))
        return (4, base + query) if query else (0, "")
    except ValueError:
        return 0, ""


def best(source, site, pid, *, provider=False):
    """Use a separate token field only for known provider rows, never for public imports."""
    if not isinstance(source, dict) or not _valid_id(site, pid) or not _matches(source, pid):
        return 0, ""
    choice = (0, "")
    if isinstance(source, Post):
        score, accepted = _checked(site, pid, source._open[1])
        # Revalidation must not upgrade a derived URL above the original share link.
        choice = min(score, source._open[0]), accepted
    for owner, info in _scopes(source):
        if not _matches(owner, pid) or not _matches(info, pid):
            continue
        # Split parameters and opaque short URLs must not cross a work boundary.
        if any(ref[0] != pid for block in (owner, info)
               for key in _FIELDS if (ref := _resource(site, block.get(key)))):
            continue
        for key in _FIELDS:
            candidate = _checked(site, pid, info.get(key))
            if candidate[0] > choice[0]:
                choice = candidate
        if provider and site == XHS and choice[0] < 3:
            query = _xhs_query(info.get("xsec_token") or info.get("xsecToken"),
                               info.get("xsec_source") or info.get("xsecSource") or "pc_search")
            if query:
                choice = 3, "https://www.xiaohongshu.com/explore/" + pid + query
    return choice


def index(*groups):
    """Index only this render's accepted rows. No process-wide state."""
    links = {}
    for group in groups:
        for row in group or []:
            if not isinstance(row, dict):
                continue
            site, pid = row.get("platform"), str(row.get("id") or "")
            if site not in (XHS, DY):
                continue
            choice = best(row, site, pid)
            if choice[0] > links.get((site, pid), (0, ""))[0]:
                links[(site, pid)] = choice
    return {key: choice[1] for key, choice in links.items()}


def search(site, title):
    """The title is already de-identified by the report renderer."""
    if not title or title in (".", "..", "〔已隐去〕"):
        return ""
    term = quote(title, safe="")
    if site == XHS:
        return "https://www.xiaohongshu.com/search_result?keyword=" + term + "&source=web_search_result_notes"
    if site == DY:
        return "https://www.douyin.com/search/" + term
    return ""


def author_searches(*groups, clean):
    """HTML-only. Never resolve an imported name, a handle, or the account ID."""
    candidates, blocked = {}, set()
    for group in groups:
        for row in group or ():
            if not isinstance(row, Post):
                continue
            site, pid = row.get("platform"), str(row.get("id") or "")
            if not _valid_id(site, pid):
                continue
            key = site, pid
            known = candidates.setdefault(key, {})
            for field in ("uid", "sec_uid", "author_id", "author"):
                s = str(row.get(field) or "").strip()
                if s and s != known.setdefault(field, s):
                    blocked.add(key)
    result = {}
    for key, values in candidates.items():
        name = values.pop("author", "")
        if (key in blocked or not name or name in values.values() or len(name) > 48
                or clean(name) != name or _CREDENTIAL.search(name)
                or re.search(r"〔已隐去〕|[<>\\@＠:=?#]|\d{8,}|[A-Za-z0-9_-]{24,}", name)
                or re.fullmatch(r"作者\s*\d+|未知作者|匿名用户|\d+", name)):
            continue
        url = search(key[0], name)
        if url:
            result[key] = url
    return result


@lru_cache(maxsize=1)
def _qr_library():
    """Load the optional bundled package only. No installation or remote fallback."""
    base = Path(__file__).resolve().parent
    for parent in (base / "vendor", base / "qr_deps"):
        entry = parent / "qrcode" / "__init__.py"
        if not entry.is_file():
            continue
        sys.path.insert(0, str(parent))
        try:
            import qrcode
            if Path(qrcode.__file__).resolve() == entry.resolve():
                return qrcode
        except (ImportError, AttributeError, OSError, TypeError):
            pass
        finally:
            sys.path.remove(str(parent))
    return None


def qr_svg(url):
    """Encode the already validated destination locally. No URL text, assets or caches."""
    qr = _qr_library() if url else None
    if qr is None or len(url) > 2300:
        return ""
    try:
        code = qr.QRCode(border=4, box_size=1, error_correction=qr.ERROR_CORRECT_M)
        code.add_data(url, optimize=0)
        code.make(fit=True)
        matrix = code.get_matrix()
    except (ValueError, OverflowError, ImportError, qr.exceptions.DataOverflowError):
        return ""
    size = len(matrix)
    # A black stroke for each run of modules, centred on its row. The four-module
    # white border is included by get_matrix(). No Pillow, fonts or SVG scripts.
    runs = []
    for y, row in enumerate(matrix):
        bits = "".join("1" if cell else "0" for cell in row)
        for m in re.finditer("1+", bits):
            runs.append(f"M{m.start()} {y}h{m.end()-m.start()}")
    return (f'<svg class="work-qr" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
            'shape-rendering="crispEdges" aria-hidden="true" focusable="false">'
            '<rect width="100%" height="100%" fill="white"/>'
            '<path stroke="black" fill="none" transform="translate(0 .5)" d="' +
            "".join(runs) + '"/></svg>')
