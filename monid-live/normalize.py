"""Read only provider responses, without credentials, network or persistent state.

Pass the value of a Monid run's output field. JSON retains canonical evidence
references. Only this observation's in-memory Post carries the opening link.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qs, urlsplit, urlunsplit

import permalink


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _field(row, *keys):
    if isinstance(row, dict):
        for key in keys:
            if row.get(key) not in (None, "", [], {}):
                return row[key]
    return None


def _map(value):
    return value if isinstance(value, dict) else {}


def _id(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (str, int)):
        raw = str(value).strip()
        if raw not in ("0", "null", "None") and re.fullmatch(r"[\w=-]{1,256}", raw, re.ASCII):
            return raw
    return None


def _flag(value):
    if value in (True, 1, "1", "true", "True"):
        return True
    if value in (False, 0, "0", "false", "False"):
        return False
    return None


def _count(value):
    # Do not turn an abbreviated label such as "1万+" into a precise count.
    raw = str(value).strip()
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+", raw):
        raw = raw.replace(",", "")
    if not re.fullmatch(r"\d{1,20}(?:\.0+)?", raw):
        return None
    return int(raw.partition(".")[0])


def _date(value):
    raw = str(value).strip()
    try:
        if re.fullmatch(r"\d+(?:\.\d+)?", raw):
            t = Decimal(raw)
            if t <= 0:
                return None
            if t >= 10**14:
                t /= 1_000_000
            elif t >= 10**11:
                t /= 1000
            dt = datetime.fromtimestamp(float(t), timezone.utc)
        else:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone(timedelta(hours=8)))
        return dt.astimezone(timezone.utc).isoformat()
    except (ValueError, OSError, InvalidOperation, OverflowError):
        return None


def _unpack(value):
    if isinstance(value, str) and value.lstrip().startswith(("{", "[")):
        try:
            return json.loads(value)
        except (ValueError, RecursionError):
            return None
    return value


_ENVELOPES = ("data", "result", "results", "items", "list", "records", "entries", "output", "response", "body")
_POST_GROUPS = ("notes", "note_list", "noteList", "aweme_list", "awemeList", "posts", "videos",
                "feeds", "feed_list", "video_list", "note_items", "works")
_POST_WRAPPERS = ("note", "note_card", "noteCard", "note_data", "note_info", "noteInfo",
                  "note_detail", "aweme_info", "awemeInfo", "aweme_detail", "awemeDetail", "aweme",
                  "note_detail_info", "item_info", "item", "post")
_AUTHOR_KEYS = ("user", "author", "user_info", "userInfo", "author_info", "authorInfo")
_AUTHOR_FIELDS = _AUTHOR_KEYS + ("author_id", "author_name", "author_uid", "author_follower_count",
                                 "sec_uid", "sec_user_id", "user_id", "userId", "user_name")


def _post_rows(value, depth=0):
    """Descend through known envelopes only. Never carry an account header into its feed."""
    if depth > 16:
        return
    value = _unpack(value)
    if isinstance(value, list):
        for row in value:
            yield from _post_rows(row, depth + 1)
        return
    if not isinstance(value, dict):
        return
    if value.get("model_type") in ("user", "topic", "hot_query", "related_query", "search_one_box", "goods"):
        return
    for key in _POST_WRAPPERS:
        inner = value.get(key)
        if isinstance(inner, dict):
            parent = {k: v for k, v in value.items() if k not in _POST_WRAPPERS + _POST_GROUPS + _ENVELOPES}
            if any(inner.get(k) for k in _AUTHOR_FIELDS):
                parent = {k: v for k, v in parent.items() if k not in _AUTHOR_FIELDS}
            child_id = _field(inner, *permalink.ITEM_KEYS)
            conflict = False
            if child_id:
                conflict = any(str(parent[k]).strip() != str(child_id).strip() for k in permalink.ITEM_KEYS
                               if parent.get(k) not in (None, ""))
                if conflict:
                    for k in permalink.SHARE_KEYS:
                        parent.pop(k, None)
                for k in permalink.ITEM_KEYS:
                    parent.pop(k, None)
            merged = permalink.wrap(value, inner, {**parent, **inner}, conflict=conflict)
            yield from _post_rows(merged, depth + 1)
            return
    groups = [value[k] for k in _ENVELOPES + _POST_GROUPS + _POST_WRAPPERS
              if isinstance(value.get(k), (list, dict)) or
              (isinstance(value.get(k), str) and value[k].lstrip().startswith(("{", "[")))]
    if groups:
        for group in groups:
            yield from _post_rows(group, depth + 1)
    else:
        yield value


def _clean_url(value):
    s = _text(value)
    if not s or "\\" in s or any(ord(c) < 32 for c in s):
        return ""
    try:
        p = urlsplit("https:" + s if s.startswith("//") else s)
        if p.scheme in ("http", "https") and p.hostname and p.username is None:
            return urlunsplit((p.scheme, p.netloc, p.path, "", ""))
    except ValueError:
        pass
    return ""


def _url_id(raw, xhs):
    """Legacy query-only references. Full resource paths go through permalink.reference."""
    try:
        p = urlsplit(_text(raw))
        domain = "xiaohongshu.com" if xhs else "douyin.com"
        if p.scheme != "https" or p.netloc.lower() not in (domain, "www." + domain, "m." + domain):
            return None
        if re.search(r"/(?:explore|discovery/item|video|note)/", p.path):
            return None
        values = parse_qs(p.query, max_num_fields=50).get("note_id" if xhs else "modal_id", [])
        return _id(values[0]) if len(values) == 1 else None
    except ValueError:
        return None


def _image(value, depth=0):
    if depth > 5:
        return ""
    if isinstance(value, dict):
        fields = ("url", "url_default", "urlDefault", "url_size_large", "url_size_pre", "url_pre",
                  "url_list", "urlList", "info_list", "download_url_list", "src", "image_url")
        value = [value[k] for k in fields if k in value]
    if isinstance(value, list):
        for item in value:
            url = _image(item, depth + 1)
            if url:
                return url
        return ""
    return _clean_url(value)


def _images(row):
    images = _field(row, "images_list", "images", "image_list", "imageList", "image_urls", "imagesList")
    if not images:
        images = _field(row.get("image_post_info"), "images")
    cover = _field(row, "cover_url", "cover_image_url", "image_url", "cover")
    cover = cover or _field(row.get("video"), "cover", "origin_cover")
    values = [cover] + (images if isinstance(images, list) else [images])
    return list(dict.fromkeys(u for item in values if (u := _image(item))))


def _author(row, xhs):
    a = _map(_field(row, *_AUTHOR_KEYS))
    nick = (_field(a, "nickname", "nickName", "name", "nick_name", "user_name")
            or _field(row, "author_name", "user_name", "nickname", "nickName")
            or (_field(row, "name") if xhs and "userId" in row else None)
            or _text(row.get("author")))
    flat = _id(_field(row, "author_id", "user_id", "userId", "authorId"))
    uid = _id(_field(a, "uid", "user_id", "userId", "id", "userid")) or _id(row.get("author_uid"))
    sec = _id(_field(a, "sec_uid", "secUid", "sec_user_id")) or _id(_field(row, "sec_uid", "sec_user_id"))
    if xhs:
        uid = uid or flat
        sec = None
    elif flat and not flat.isdigit():
        sec = sec or flat
    else:
        uid = uid or flat
    if sec and sec.isdigit():
        uid, sec = uid or sec, None
    count = _field(a, "follower_count", "fans_count", "fans", "followers", "followerCount")
    followers = _count(count if count is not None else _field(row, "author_follower_count", "followers"))
    return dict(author=_text(nick) or None, author_id=sec or uid, uid=uid, sec_uid=sec, followers=followers)


def posts(output, platform, *, expected_author_id=None):
    """Normalize search, detail and account feeds. Optionally require an exact account ID."""
    platform = str(platform).strip().lower()
    if platform in ("小红书", "xhs", "xiaohongshu", "rednote"):
        xhs = True
    elif platform in ("抖音", "dy", "douyin"):
        xhs = False
    else:
        raise ValueError("仅支持小红书和抖音。")
    found, conflicts = {}, set()
    for row in _post_rows(output):
        if _flag(row.get("is_deleted")) or _flag(row.get("is_private")):
            continue
        if _field(row, "cid", "comment_id", "reply_to_id") or "is_reply" in row:
            continue
        identity = _field(row, "note_id", "noteId") if xhs else _field(row, "aweme_id", "awemeId", "video_id")
        pid = _id(identity) or _id(row.get("id")) or _id(_field(row, "item_id", "itemId"))
        by_url, kind = permalink.reference(row, permalink.XHS if xhs else permalink.DY, pid)
        raw_url = _field(row, "url", "note_url", "share_url", "noteLink")
        pid = pid or by_url or _url_id(raw_url, xhs)
        if not pid or pid in conflicts:
            continue
        title = _text(_field(row, "title", "display_title", "displayTitle", "item_title", "post_title"))
        text = _text(_field(row, "desc", "description", "content", "text", "caption"))
        if not (text or title or _field(row, "images_list", "images", "image_urls", "video")):
            continue
        actor = _author(row, xhs)
        if expected_author_id is not None and str(expected_author_id).strip() not in (
                actor["author_id"], actor["sec_uid"], actor["uid"]):
            continue
        url = f"https://www.xiaohongshu.com/explore/{pid}"
        if not xhs:
            kind = "note" if kind == "note" or _field(row, "media_type") in ("image", "photo") else "video"
            url = f"https://www.douyin.com/{kind}/{pid}"
        stats = {**row, **_map(_field(row, "statistics", "interact_info", "interactInfo", "interaction_info", "stats"))}
        stamp = _field(row, "timestamp", "create_time", "createTime", "time", "publish_time",
                       "publishTime", "posted_at", "published_at", "publish_ts")
        p = permalink.Post(id=pid, platform="小红书" if xhs else "抖音", url=url, **actor,
                 title=title or text[:60], text=text or None, published_at=_date(stamp),
                 likes=_count(_field(stats, "liked_count", "digg_count", "like_count", "likedCount", "likeCount", "likeNum", "likes")),
                 saves=_count(_field(stats, "collected_count", "collect_count", "fav_count", "collectedCount", "collectCount", "favNum", "saves")),
                 comments_count=_count(_field(stats, "comments_count", "comment_count", "commentsCount", "commentCount", "cmtNum")),
                 shares=_count(_field(stats, "shared_count", "share_count", "shareCount", "sharedCount", "shares")),
                 views=_count(_field(stats, "play_count", "view_count", "readNum", "views")) or None,
                 images=_images(row), transcript=None, comments=[],
                 is_ad=_flag(row.get("is_ad")), is_cooperation_note=_flag(row.get("is_cooperation_note")),
                 has_goods=_flag(_field(row, "has_goods", "is_goods_note")),
                 is_pinned=_flag(_field(row, "is_pinned", "is_top")), is_truncated=_flag(row.get("is_truncated")))
        p.prefer(permalink.best(row, p["platform"], pid, provider=True))
        prior = found.get(pid)
        if prior and any(prior[k] and p[k] and prior[k] != p[k] for k in ("sec_uid", "uid")):
            conflicts.add(pid)
            found.pop(pid)
        elif not prior:
            found[pid] = p
        else:
            prior.prefer(p._open)
            for key, value in p.items():
                if prior[key] in (None, "", []):
                    prior[key] = value
            prior["author_id"] = prior["sec_uid"] or prior["uid"]
    return list(found.values())


_CONTACT = re.compile(
    r"https?://[^\s，。！？]+|www\.[^\s，。！？]+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"
    r"|[@＠][^\s，。！？：:、；;@＠]+|(?<!\d)(?:\+?86[- ]?)?1[3-9]\d[- ]?\d{4}[- ]?\d{4}(?!\d)"
    r"|(?i:微信号?|vx|v信|wechat|qq|抖音号|小红书号|电话|手机)[:：\s]*[A-Za-z0-9_-]{5,}"
    r"|(?<!\d)\d{9,20}(?!\d)"
)
_REPLY_KEYS = ("sub_comments", "sub_comment_list", "subComments", "reply_comment", "reply_comments",
               "replies", "reply_list", "l1L2Comments")


def _comment_rows(value, depth=0):
    if depth > 12:
        return
    value = _unpack(value)
    if isinstance(value, list):
        for c in value:
            yield from _comment_rows(c, depth + 1)
    elif isinstance(value, dict):
        if isinstance(value.get("comment"), dict):
            value = {**value, **value["comment"]}
        if _text(_field(value, "content", "text", "comment_text", "commentText")):
            yield value
            return
        for k in _ENVELOPES + ("comments", "comment_list", "commentList", "comments_preview") + _REPLY_KEYS:
            if k in value:
                yield from _comment_rows(value[k], depth + 1)


def _comment_text(c):
    text = _text(_field(c, "text", "content", "comment_text", "commentText"))
    text = re.sub(r"^回复\s*[^：:\n]{1,32}[：:]\s*", "", text)
    text = _CONTACT.sub("〔已隐去〕", text)
    whom = [c.get("author_name"), c.get("reply_to_author_name"),
            _field(c.get("user"), "nickname", "nick_name"),
            _field(c.get("target_comment"), "author_name")]
    for name in whom:
        if len(_text(name)) >= 2:
            text = text.replace(name.strip(), "〔已隐去〕")
    return text


def comments(output, *, keep_ids=False):
    """Sanitize discussion threads. keep_ids exposes comment IDs for follow-up calls only."""
    def read(value, depth):
        if depth > 8:
            return []
        by_id, items = {}, []
        for c in _comment_rows(value):
            cid = _id(_field(c, "comment_id", "cid", "id", "idStr"))
            if cid and cid in by_id:
                continue
            text = _comment_text(c)
            parent = _id(_field(c, "reply_to_id", "parent_comment_id", "reply_id", "root_comment_id"))
            nested = read(_field(c, *_REPLY_KEYS), depth+1)
            item = dict(text=text, likes=_count(_field(c, "like_count", "digg_count", "liked_count", "likes", "likeCount")),
                        reply_count=_count(_field(c, "sub_comment_count", "reply_comment_total", "reply_count", "subCommentCount")),
                        is_reply=bool(depth or parent or _flag(c.get("is_reply"))),
                        is_author=_flag(_field(c, "is_author", "is_note_author", "isAuthor", "is_author_comment")),
                        liked_by_author=_flag(c.get("liked_by_author")),
                        is_pinned=_flag(_field(c, "is_pinned", "is_top")), replies=nested)
            if keep_ids:
                item["id"] = cid
            if cid:
                by_id[cid] = item
            items.append((parent, item))
        result = []
        for parent, item in items:
            root = by_id.get(parent)
            if root is not None and not root["is_reply"]:
                if item not in root["replies"]:
                    root["replies"].append(item)
            else:
                result.append(item)
        return result
    return read(output, 0)


def transcript(output):
    """Return spoken text only. Fall back to ordered speech segments if needed."""
    def walk(value, depth):
        if depth > 12:
            return ""
        value = _unpack(value)
        if isinstance(value, list):
            return next((s for item in value if (s := walk(item, depth + 1))), "")
        if not isinstance(value, dict) or value.get("empty_reason"):
            return ""
        for key in _ENVELOPES:
            if key in value:
                speech = walk(value[key], depth + 1)
                if speech:
                    return speech
        words = _text(_field(value, "transcript", "text"))
        if words:
            return words
        segments = value.get("segments")
        if isinstance(segments, list):
            return "\n".join(line for s in segments if (line := _text(_field(s, "text", "content"))))
        return ""
    return walk(output, 0)
