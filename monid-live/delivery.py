"""Finish an offline report. Running this module never queries Monid."""
import argparse
from pathlib import Path
import json
import webbrowser

import audit_html
import edition


def checked(view):
    """Fail closed before opening a malformed page. Never log signed destinations."""
    view = Path(view).resolve()
    audit = audit_html.audit(view)
    marker = '<!--monid-offline-result-->'
    if audit["ok"]:
        data = view.read_text(encoding="utf-8")
        if marker in data:
            counts = audit["counts"]
            n = counts["unique_original"]
            note = f'离线核对了 {n} 个不同的原作入口。' if n else '本页没有可直达平台的原作入口。'
            note += '已核对页内跳转。平台登录状态和链接时效需另行确认。'
            view.write_text(data.replace(marker, '<p class="muted">'+note+'</p>'), encoding="utf-8")
            audit = audit_html.audit(view)
    (view.parent / "链接检查.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    if not audit["ok"]:
        print("网页链接未通过离线检查，请查看", str(view.parent / "链接检查.json"), flush=True)
        raise ValueError("网页链接未通过离线检查。")
    return view


def show(view):
    target = Path(view).resolve()
    if not target.as_uri().startswith("file:///") or target.suffix.lower() != ".html" or not target.is_file():
        raise ValueError("请提供本机的 HTML 报告。")
    try:
        if webbrowser.open(target.as_uri(), new=2):
            return True
    except (OSError, webbrowser.Error):
        pass
    print("浏览器没有自动打开，请双击", str(target), flush=True)
    return False


def brief(folder, *, title, summary, stamp, sections, metrics=(), cover=None, caption=""):
    """Render a curated Monid summary. Use report.render for social work cards."""
    if not sections:
        raise ValueError("请提供本次研究的总结章节。")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    view = folder / "打开报告.html"
    if view.exists():
        raise FileExistsError("请为新报告选择独立目录。")
    nav, body = [], []
    for i, item in enumerate(sections, 1):
        key = "part-" + str(i)
        heading = item["heading"]
        nav.append((key, item.get("label") or heading[:6]))
        body.append(f'<section id="{key}"><h2>{edition.enc(heading)}</h2>')
        for text in item["paragraphs"]:
            body.append(f'<p>{edition.enc(text)}</p>')
        body.append('</section>')
    html = edition.page(title=title, lead=summary, stamp=stamp, kind="brief",
                        metrics=metrics, nav=nav, sections="".join(body),
                        cover=cover, caption=caption,
                        script=edition.NAV_JS, hash_nav=False)
    view.write_text(html, encoding="utf-8")
    return checked(view)


def main():
    parser = argparse.ArgumentParser(description="把已整理的 Monid 摘要离线排版成网页。")
    parser.add_argument("summary", type=Path, help="UTF-8 JSON 摘要")
    parser.add_argument("--out", required=True, type=Path, help="本次报告独立目录")
    parser.add_argument("--no-open", action="store_true", help="生成后不启动浏览器")
    args = parser.parse_args()
    data = json.loads(args.summary.read_text(encoding="utf-8-sig"))
    view = brief(args.out, **data)
    print(str(view), flush=True)
    if not args.no_open:
        show(view)


if __name__ == "__main__":
    main()
