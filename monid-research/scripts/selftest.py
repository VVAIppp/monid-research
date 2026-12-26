"""Run in an isolated temporary directory. Never import the API client."""
from concurrent.futures import ThreadPoolExecutor
import tempfile
from pathlib import Path
import unittest
import sqlite3
import journal
from publish import publish, fingerprint, Invalid, LAB
import normalize


class LocalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "batch.sqlite"
        self.row = dict(id="1"*24, platform="小红书", title="本地验证", likes=0)
        self.d = dict(title="示例", posts=[self.row], scope="单一检索")
        self.out = self.root / "new"

    def test_no_implicit_grant(self):
        with self.assertRaises(ValueError):
            journal.start(self.db, "1")
        self.assertFalse(self.db.exists())
        with self.assertRaises(sqlite3.OperationalError):
            journal.status(self.db)
        journal.start(self.db, "0", authorized=True)
        with self.assertRaises(ValueError):
            journal.reserve(self.db, "A", ".01")
        with self.assertRaises(ValueError):
            journal.reserve(self.db, "A", "0.01")
        with self.assertRaises(FileExistsError):
            journal.start(self.db, "1", authorized=True)

    def test_loss_and_restart(self):
        journal.start(self.db, "0.05", authorized=True)
        first = journal.reserve(self.db, "a", "0.03")
        for step in ("a","b"):
            with self.assertRaises(ValueError):
                journal.reserve(self.db, step, "0.01")
        self.assertEqual(journal.status(self.db)["calls"][0]["request_id"], first["request_id"])
        journal.attach(self.db, "a", "run1")
        with self.assertRaises(ValueError):
            journal.settle(self.db, "a", "other", "成功", "0.01", 1)
        journal.settle(self.db, "a", "run1", "返回空", "0.02", 0)
        self.assertEqual(journal.status(self.db)["remaining"], "0.03")
        with self.assertRaises(ValueError):
            journal.reserve(self.db, "b", "0.04")
        with self.assertRaises(ValueError):
            journal.reserve(self.db, "a", "0.01")
        journal.reserve(self.db, "b", "0.03")
        journal.attach(self.db, "b", "run2")
        journal.settle(self.db, "b", "run2", "失败", "0.01")
        self.assertEqual(journal.status(self.db)["reported_usd"], "0.03")

    def test_one_permit_under_contention(self):
        journal.start(self.db, "1", authorized=True)
        def attempt(i):
            try:
                return bool(journal.reserve(self.db, "a", "0.01"))
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=6) as workers:
            self.assertEqual(sum(workers.map(attempt, range(10))), 1)

    def test_guard_and_recovery(self):
        target, _, _ = publish(self.d, out=self.out)
        sha = fingerprint(target)
        with self.assertRaises(Invalid):
            publish(self.d, out=self.out)
        self.d["title"] = "修订"
        _, backup, _ = publish(self.d, revise=target, expected=sha)
        self.assertEqual(sha, fingerprint(backup))
        changed = fingerprint(target)
        with self.assertRaises(Invalid):
            publish(self.d, revise=target, expected=sha)
        self.assertEqual(changed, fingerprint(target))

    def test_credential_in_field(self):
        for val in ("Authorization: Bearer EXAMPLE", "access_token%3Dtest", "13800000000"):
            with self.assertRaises(Invalid):
                publish(dict(self.d, title=val), out=self.out)
            self.assertFalse(self.out.exists())

    def test_private_conflicts_and_no_guessed_video(self):
        self.d["posts"] += [dict(self.row, is_private=True), dict(self.row, id="12345", platform="抖音")]
        page, _, checks = publish(self.d, out=self.out)
        self.assertEqual(checks["counts"]["original"], 0)
        self.assertEqual(page.read_text("utf-8").count(" data-evidence="), 1)

    def test_keep_in_memory_post(self):
        self.d["posts"] = normalize.posts([dict(self.row, xsec_token="Mock+Only")], "小红书")
        page, _, checks = publish(self.d, out=self.out)
        self.assertEqual(checks["counts"]["original"], 1)
        self.assertIn("Mock%2BOnly", page.read_text("utf-8"))
        public, _, _ = publish(self.d, out=self.root/"public", share=True)
        self.assertNotIn("Mock", public.read_text("utf-8"))

    def test_revise_only_specified_part(self):
        one,_,_ = publish(self.d, out=self.out)
        sha = fingerprint(one)
        self.d["analysis"] = dict(judgment="先复核", reason="有依据", action="再对照", limit="只有一项",
                                  refs=[["小红书", self.row["id"]]])
        with self.assertRaises(Invalid):
            publish(self.d, revise=one, expected=sha)
        publish(self.d, revise=one, expected=sha, edit="analysis")
        sha = fingerprint(one)
        self.row["share_url"] = "https://www.xiaohongshu.com/explore/"+self.row["id"]+"?xsec_token=ExampleMock1"
        with self.assertRaises(Invalid):
            publish(self.d, revise=one, expected=sha, edit="analysis")
        publish(self.d, revise=one, expected=sha, edit="links")
        sha = fingerprint(one)
        for kind in ("analysis","links","title"):
            with self.assertRaises(Invalid):
                publish(dict(self.d, ledger={"reported_usd":"0.01"}), revise=one, expected=sha, edit=kind)
        self.assertEqual(sha, fingerprint(one))

    def test_labels_and_author(self):
        for val in ("密码：模拟密文", "登录凭据 = 示例", "验证码 123456", "token%253Dtest", "电话：138-0000-0000"):
            with self.assertRaises(Invalid):
                publish(dict(self.d, title=val), out=self.out)
        self.row["author"] = "内部代号甲"
        _,_,checks = publish(self.d, out=self.out)
        self.assertEqual(checks["counts"]["author_search"],0)

    def test_billing_does_not_determine_provider_status(self):
        for ix,state in enumerate(("成功", "返回空", "失败", "费用待核")):
            bill = dict(calls=[dict(name="查询",status=state,usd=None)],pending=1)
            f,_,_ = publish(dict(self.d,ledger=bill), out=self.root/str(ix))
            html = f.read_text("utf8")
            self.assertIn("1 笔费用待核", html)
            self.assertEqual("次请求未成功" in html, state == "失败")
            self.assertEqual("项未返回可用数据" in html, state == "返回空")
        f,_,_ = publish(dict(self.d,ledger={"budget_usd":"0.01","reported_usd":"0.03"}), out=self.out)
        self.assertIn("超出预算",f.read_text("utf8"))

    def test_swap_identical_works(self):
        from copy import deepcopy
        for direct in (False, True):
            row = dict(self.row)
            if direct:
                row["share_url"] = "https://www.xiaohongshu.com/explore/"+row["id"]+"?xsec_token=ExampleOld"
            data = dict(self.d, posts=[row], analysis=dict(
                judgment="候选", reason="先核对", action="对照", limit="样本少", refs=[["小红书",row["id"]]]))
            f,_,_ = publish(data, out=self.root/str(direct))
            sha = fingerprint(f)
            swapped = deepcopy(data)
            other = swapped["posts"][0]
            other["id"] = "2"*24
            swapped["analysis"]["refs"][0][1] = other["id"]
            if direct:
                other["share_url"] = row["share_url"].replace(row["id"],other["id"])
            for kind in ("links","analysis","title"):
                with self.assertRaises(Invalid):
                    publish(swapped, revise=f, expected=sha, edit=kind)
                self.assertEqual(sha, fingerprint(f))
            if direct:
                row["share_url"] = row["share_url"].replace("ExampleOld","ExampleNew")
                publish(data, revise=f, expected=sha, edit="links")
                self.assertIn("ExampleNew", f.read_text("utf-8"))
                self.assertNotIn("ExampleOld", f.read_text("utf-8"))
            data["analysis"]["reason"] = "只修改判断依据"
            publish(data, revise=f, expected=fingerprint(f), edit="analysis")
            self.assertIn("只修改判断依据", f.read_text("utf-8"))

    def test_journal_handoff(self):
        journal.start(self.db, "0.05", authorized=True)
        permit = journal.reserve(self.db, "step1", "0.03")
        journal.attach(self.db, "step1", "known_run")
        journal.settle(self.db,"step1","known_run","成功","0.02",1)
        bill = journal.report_ledger(self.db)
        self.assertNotIn(permit["request_id"], str(bill))
        self.assertNotIn("known_run", str(bill))
        f,_,_ = publish(dict(self.d, ledger=bill),out=self.out)
        self.assertIn("0.02 USD", f.read_text("utf-8"))

    def test_mixed_input_and_wrong_labels(self):
        with self.assertRaises(Invalid):
            publish(dict(self.d, sections=[{"heading":"另一批"}]),out=self.out)
        with self.assertRaises(Invalid):
            publish(dict(self.d, analysis=dict(refs=[["抖音","2"]])),out=self.out)
        self.assertFalse(self.out.exists())

    def test_bad_ledger_and_empty(self):
        with self.assertRaises(Invalid):
            publish(dict(self.d, ledger=dict(calls=[dict(usd="0.04")], reported_usd="0.01")), out=self.out)
        result, _, _ = publish(dict(self.d, posts=[]), out=self.out)
        self.assertIn("没有可用作品", result.read_text("utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

