"""提案・キャンペーンの表が無いときの知らせ・cron の例の試験。 python3 -m unittest discover -s tests"""
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from kadsai import proposals as prop  # noqa: E402
from kadsai import report  # noqa: E402
from kadsai.config import Config  # noqa: E402
from kadsai.csvimport import import_csv  # noqa: E402
from kadsai.rules import analyze  # noqa: E402

DAY = dt.date(2026, 12, 29)
TERMS = "検索語句,キャンペーン,広告グループ,表示回数,クリック数,費用,コンバージョン\n畳 diy,畳,一般,410,17,\"3,230\",0\n畳 料金,畳,一般,820,41,\"8,610\",4\n"
CAMP = "日,キャンペーン,表示回数,クリック数,費用,コンバージョン\n2026-12-29,畳,1230,58,\"11,840\",4\n"


class ProposalTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        p = os.path.join(self.dir.name, "kadsai.json")
        with open(p, "w", encoding="utf-8") as h:
            json.dump({"customer_id": "1"}, h)
        self.cfg = Config(p)
        self.load(TERMS, "search_terms")

    def tearDown(self):
        self.dir.cleanup()

    def load(self, text, kind):
        p = os.path.join(self.dir.name, "a.csv")
        with open(p, "w", encoding="utf-8") as h:
            h.write(text)
        import_csv(self.cfg, p, kind, date="2026-12-29")

    def collect(self):
        r = analyze(self.cfg, DAY)
        return prop.collect(self.cfg, "2026-12-29", r["findings"] if isinstance(r, dict) else r[1])[0]

    def summary(self):
        r = analyze(self.cfg, DAY)
        return (r["summary"], r["findings"]) if isinstance(r, dict) else r

    def test_rejected_negative_does_not_come_back(self):
        self.assertEqual(self.collect(), 1)
        prop.reject(self.cfg, [1])
        self.assertEqual(self.collect(), 0)
        # 前の版で却下したもの（決めた日が無い）も同じ
        items = prop.load(self.cfg)
        items[0].pop("decided")
        prop.save(self.cfg, items)
        self.assertEqual(self.collect(), 0)

    def test_rejected_budget_comes_back_after_the_period(self):
        f = [dict(title="a", detail="b", proposal=dict(kind="raise_budget", campaign_id=5, ratio=1.2))]
        self.assertEqual(prop.collect(self.cfg, "2026-12-29", f)[0], 1)
        prop.reject(self.cfg, [1])
        self.assertEqual(prop.collect(self.cfg, "2026-12-29", f)[0], 0)
        items = prop.load(self.cfg)
        items[0]["decided"] = (dt.datetime.now() - dt.timedelta(days=31)).isoformat(timespec="seconds")
        prop.save(self.cfg, items)
        self.assertEqual(prop.collect(self.cfg, "2026-12-29", f)[0], 1)

    def test_note_when_only_search_terms_are_imported(self):
        s, f = self.summary()
        self.assertIn("費用 11,840円", s["note"])
        for text in (report.markdown(self.cfg, s, f), report.short_text(self.cfg, s, f), report.html_report(self.cfg, s, f)):
            self.assertIn(s["note"], text)
        self.load(CAMP, "campaign")
        self.assertNotIn("note", self.summary()[0])

    def test_cron_example_passes_the_env(self):
        with open(os.path.join(ROOT, "examples", "kadsai.cron"), encoding="utf-8") as h:
            line = [x for x in h if re.match(r"\d", x)][0]
        cmd = line.split("* * *", 1)[1].strip().replace("/opt/kadsai", self.dir.name)
        cmd = re.sub(r"/usr/bin/python3 -m kadsai run .*", "sh -c 'echo $LINE_CHANNEL_ACCESS_TOKEN'", cmd)
        with open(os.path.join(self.dir.name, ".env"), "w") as h:
            h.write("LINE_CHANNEL_ACCESS_TOKEN=abc\n")
        self.assertEqual(subprocess.run(["sh", "-c", cmd], capture_output=True, text=True).stdout.strip(), "abc")


if __name__ == "__main__":
    unittest.main()
