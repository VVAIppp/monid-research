"""Render and validate locally before committing one HTML. No Monid or network client."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import sys
from tempfile import TemporaryDirectory
import uuid

import re
from runtime import LAB, delivery, audit_html, in_memory
from model import snapshot, Invalid, require
from page import brief, social, MARKER


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(html):
    try:
        return in_memory(html)
    except ValueError:
        raise Invalid("网页未通过内存检查，未发布。") from None


def title_free(source):
    return re.sub(r"<(title|h1)>[^<]*</(title|h1)>", "", source)


def tag(source, model):
    # Bind each visible row and each reference to (site, work_id) even for search-only works.
    # Revisions may only change the selected portion. Parameters never appear in metadata as text.
    def digest(value):
        raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",",":"))
        return hashlib.sha256(raw.encode()).hexdigest()
    def neutral(row):
        return {k:v for k,v in row.items() if k not in ("url","author","search")}
    if "rows" in model:
        base = {k:v for k,v in model.items() if k not in ("claim","rows","title")}
        base["rows"] = [neutral(r) for r in model["rows"]]
        claim = model["claim"]
        if claim:
            claim = dict(claim, refs=[neutral(r) for r in claim["refs"]])
        identity = [(r["site"],r["work_id"]) for r in model["rows"]]
        marks = dict(identity=digest(identity), links=digest([base,claim]), analysis=digest([base,model["rows"]]))
    else:
        marks = {}
    return source + "".join(f"<!--mr-{k}-{v}-->" for k,v in marks.items())


def protect(old, new, edit):
    if edit != "full":
        key = r"<!--mr-identity-[a-f0-9]{64}-->"
        require(re.findall(key, old) == re.findall(key, new),
                "作品身份、平台或次序变动，已停止局改。请核对原批次。")
    if edit == "title":
        require(title_free(old) == title_free(new), "除标题外还有变化。请在新目录预览差异，原件已保留。")
    elif edit in ("links","analysis"):
        pattern = "<!--mr-" + edit + "-[a-f0-9]{64}-->"
        found = re.findall(pattern, old)
        require(len(found) == 1 and found == re.findall(pattern, new)
                and re.findall(r"<h1>[^<]*</h1>", old) == re.findall(r"<h1>[^<]*</h1>", new),
                "修订范围之外的数据发生变化，请复核原件与同批来源。")
    else:
        require(edit == "full", "请核对修订范围。")


def publish(data, *, out=None, revise=None, expected=None, share=False, edit="title"):
    require(isinstance(data, dict) and ((out is None) != (revise is None)))
    require(not share or revise is None, "分享副本必须使用独立新目录。")
    require(not (out and expected), "只有修订可使用原文件摘要。")
    if revise is not None:
        target = Path(revise).absolute()
        require(target.suffix.lower() == ".html" and target.is_file() and not target.is_symlink()
                and fingerprint(target) == expected, "原件不匹配。保留现场，请重新核对文件摘要。")
        require(MARKER in target.read_text("utf-8"), "旧版或定制报告请走原模板修订。")
        parent = target.parent
    else:
        folder = Path(out).absolute()
        require(not folder.exists(), "新报告须用不存在的独立目录。")
        parent = folder.parent
        target = folder / "打开报告.html"
    if "posts" in data:
        model = snapshot(data, share)
        html = tag(social(model), model)
    else:
        html = brief(data)
    if revise is not None:
        protect(target.read_text("utf-8"), html, edit)
    checks = validate(html)
    parent.mkdir(parents=True, exist_ok=True)
    backup = None
    with TemporaryDirectory(dir=parent, prefix=".monid-") as tmp:
        stage = Path(tmp) / target.name
        stage.write_bytes(html.encode("utf-8"))
        require(audit_html.audit(stage)["ok"], "复查失败，原文件未变。")
        if revise is None:
            folder.mkdir()
            try:
                stage.rename(target)
            except OSError:
                folder.rmdir()
                raise
        else:
            lock = target.with_name("." + target.name + ".lock")
            with lock.open("xb"):
                pass
            try:
                require(fingerprint(target) == expected, "检测到并行改动，未覆盖。")
                if fingerprint(stage) != expected:
                    backup = parent / (target.stem + ".backup-" + uuid.uuid4().hex[:12] + ".html")
                    # Exclusive copy, never link: a later in-place edit cannot change the backup.
                    with backup.open("xb") as f:
                        f.write(target.read_bytes())
                        f.flush()
                        os.fsync(f.fileno())
                    require(fingerprint(backup) == expected == fingerprint(target), "现场变化，保留原件与副本。")
                    os.replace(stage, target)
            finally:
                lock.unlink()
    return target, backup, checks


def unique(pairs):
    values = {}
    for key, value in pairs:
        require(key not in values, "输入含重复字段。")
        values[key] = value
    return values


def main():
    cli = argparse.ArgumentParser(description="已有结果离线制版。修订前请记录原件 SHA256。")
    cli.add_argument("input", help="UTF-8 JSON 文件或 -（标准输入）")
    dest = cli.add_mutually_exclusive_group(required=True)
    dest.add_argument("--out", type=Path, help="不存在的输出目录")
    dest.add_argument("--revise", type=Path, help="同模板报告，自动保留备份")
    cli.add_argument("--expected", help="修订前原件的 SHA256")
    cli.add_argument("--edit", choices=("title","analysis","links","full"), default="title",
                     help="默认只改标题。其余分别为分析、链接、经确认的整页改版")
    cli.add_argument("--share", action="store_true", help="另出无签名、无短链的副本")
    cli.add_argument("--no-open", action="store_true")
    args = cli.parse_args()
    try:
        raw = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
        target, backup, checks = publish(data, out=args.out, revise=args.revise, share=args.share,
                                         expected=args.expected.lower() if args.expected else None, edit=args.edit)
    except Invalid as err:
        raise SystemExit(str(err)) from None
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError, OverflowError):
        raise SystemExit("未完成。核对输入结构、目录权限、修订锁及实验室版本。请保留原件，不要重查数据。") from None
    print(target)
    if backup:
        print("本地回退副本", backup)
    print(json.dumps(checks, ensure_ascii=False))
    if not args.no_open:
        delivery.show(target)


if __name__ == "__main__":
    main()

