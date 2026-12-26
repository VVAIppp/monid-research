"""Single boundary for the pre-installed local templates. Never fetch packages."""
from pathlib import Path
import sys

# When migrating, set LAB here to a trusted local installation after reviewing its code.
LAB = Path.home() / "Documents" / "ChatGPT" / "爆款选题实验室" / "monid-live"
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(LAB)]
try:
    for name in ("audit_html.py", "edition.py", "delivery.py", "permalink.py", "edition.css"):
        path = LAB / name
        if not path.is_file() or path.resolve().parent != LAB.resolve():
            raise ImportError
    import audit_html
    import delivery
    import edition
    import permalink
    for module, api in (
        (audit_html, ("audit","_Page","_decode","SECRET","X_SIGN")),
        (edition, ("page","NAV_JS","stamp_text")), (delivery, ("show",)),
        (permalink, ("Post","search","best","_valid_id","_matches","_SHORT","author_searches","qr_svg","XHS","DY"))
    ):
        if Path(module.__file__).resolve().parent != LAB.resolve() or not all(hasattr(module,k) for k in api):
            raise ImportError
except (ImportError, OSError, SyntaxError):
    raise SystemExit("本地实验室缺失或接口不兼容。请按技能的离线降级步骤交付，未执行查询。") from None


def in_memory(html):
    parser = audit_html._Page()
    parser.feed(html)
    parser.close()
    checks = parser.result(HERE)
    if not checks["ok"] or checks["counts"]["local_files"]:
        raise ValueError("内存核验未通过。")
    return checks


def valid_id(site, pid, row):
    return (permalink._valid_id(site, pid) and permalink._matches(row, pid)
            and set(pid) != {"0"})


def original(row, site, pid, share):
    from urllib.parse import urlsplit
    # A normalized Post has a synthesized canonical URL. Use only the attested share field.
    source = {"url": row._open[1]} if isinstance(row, permalink.Post) else row
    url = permalink.best(source, site, pid)[1]
    if not url:
        return ""
    host = urlsplit(url).netloc
    if host in permalink._SHORT[site] and (share or not isinstance(row, permalink.Post)):
        return ""
    if site == permalink.XHS and share:
        return ""
    return url

