"""Offline, one SQLite journal per authorized batch. Does not import a network client."""
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
import re
import sqlite3
import uuid


def money(value):
    if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,16})?", str(value)):
        raise ValueError("请核对非负美元金额，使用十进制，不要四舍五入。")
    return Decimal(str(value))


def check_id(value):
    if (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value)
            or re.search(r"monid_live_|^sk-|cookie|bearer|token|secret", value, re.I)):
        raise ValueError("只允许本地步骤代号或有效运行号。")
    return value


@contextmanager
def _db(path):
    # Never create a fresh budget on a missing recovery path.
    con = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=rw", uri=True, timeout=5)
    con.row_factory = sqlite3.Row
    try:
        with con:
            con.execute("BEGIN IMMEDIATE")
            yield con
    finally:
        con.close()


def start(path, budget, *, authorized=False):
    cap = money(budget)
    if authorized is not True:
        raise ValueError("缺少本批授权。")
    Path(path).touch(exist_ok=False)
    with _db(path) as db:
        db.execute("CREATE TABLE batch(cap TEXT NOT NULL)")
        db.execute("INSERT INTO batch VALUES(?)", (str(cap),))
        db.execute("""CREATE TABLE calls(step TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL,
                    limit_usd TEXT NOT NULL, run_id TEXT UNIQUE, state TEXT NOT NULL, usd TEXT, items INTEGER)""")


def _summary(db):
    cap = money(db.execute("SELECT cap FROM batch").fetchone()[0])
    rows = [dict(x) for x in db.execute("SELECT * FROM calls ORDER BY rowid")]
    paid = sum((money(x["usd"]) for x in rows if x["usd"] is not None), Decimal(0))
    held = sum((money(x["limit_usd"]) for x in rows if x["usd"] is None), Decimal(0))
    return dict(budget_usd=str(cap), reported_usd=str(paid), held_usd=str(held),
                reserved_usd=str(sum((money(x["limit_usd"]) for x in rows), Decimal(0))),
                pending=sum(x["usd"] is None for x in rows), remaining=str(cap-paid-held),
                calls=[dict(x, name=x["step"], status=x["state"]) for x in rows])


def report_ledger(path):
    """Minimal handoff: never export internal run or request identifiers to a report."""
    summary = status(path)
    return {**{k:summary[k] for k in ("budget_usd","reported_usd","held_usd","reserved_usd","pending")},
            "calls":[{k:c[k] for k in ("name","status","usd","items")} for c in summary["calls"]]}


def status(path):
    with _db(path) as db:
        return _summary(db)


def reserve(path, step, limit_usd):
    """Only this fresh return authorizes a single dispatch. Any interruption stays unknown."""
    check_id(step)
    amount = money(limit_usd)
    with _db(path) as db:
        summary = _summary(db)
        if summary["pending"] or any(x["step"] == step for x in summary["calls"]):
            raise ValueError("先查原记录。待核或已登记的步骤不可重发。")
        if amount > money(summary["remaining"]):
            raise ValueError("超过本批剩余额度。")
        request_id = "mr-" + uuid.uuid4().hex
        db.execute("INSERT INTO calls(step,request_id,limit_usd,state) VALUES(?,?,?,?)",
                   (step, request_id, str(amount), "提交待核"))
    return dict(request_id=request_id, limit_usd=str(amount))


def _find(db, step):
    row = db.execute("SELECT * FROM calls WHERE step=?", (check_id(step),)).fetchone()
    if row is None:
        raise ValueError("步骤未登记。")
    return row


def attach(path, step, run_id):
    """Bind only a run verified against the original request. Never replace an association."""
    check_id(run_id)
    with _db(path) as db:
        row = _find(db, step)
        if row["run_id"] == run_id:
            return
        if row["run_id"] is not None:
            raise ValueError("运行号冲突。")
        db.execute("UPDATE calls SET run_id=?,state='结果待核' WHERE step=?", (run_id, step))


def settle(path, step, run_id, state, usd, items=None):
    """Only final provider outcomes and verified amounts release the hold."""
    check_id(run_id)
    if state not in ("成功", "返回空", "失败", "已取消"):
        raise ValueError("非终态不能结算。")
    if items is not None and (type(items) is not int or items < 0):
        raise ValueError("条数无效。")
    if (state == "返回空" and items != 0) or (state == "成功" and items == 0):
        raise ValueError("条数与状态不一致。")
    amount = money(usd)
    with _db(path) as db:
        row = _find(db, step)
        if row["run_id"] != run_id or amount > money(row["limit_usd"]):
            raise ValueError("费用或运行号异常，保持冻结，人工核账。")
        if row["usd"] is not None:
            if (row["state"], money(row["usd"]), row["items"]) == (state, amount, items):
                return
            raise ValueError("已结算，记录冲突。")
        db.execute("UPDATE calls SET state=?,usd=?,items=? WHERE step=?", (state, str(amount), items, step))

