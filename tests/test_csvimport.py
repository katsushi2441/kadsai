"""CSV の取り込みの試験。 python3 -m unittest discover -s tests"""
import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kadsai import db  # noqa: E402
from kadsai.csvimport import import_csv  # noqa: E402


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.cfg = types.SimpleNamespace(db=os.path.join(self.dir.name, "o", "k.db"), customer_id="1")

    def tearDown(self):
        self.dir.cleanup()

    def load(self, text, kind, date=None):
        p = os.path.join(self.dir.name, "a.csv")
        with open(p, "w", encoding="utf-8-sig") as h:
            h.write(text)
        return import_csv(self.cfg, p, kind, date=date)

    def rows(self, table):
        con = db.connect(self.cfg.db)
        try:
            return db.q(con, f"SELECT * FROM {table} ORDER BY date, cost DESC")
        finally:
            con.close()

    TERMS = ("検索語句レポート\n検索語句,キャンペーン,広告グループ,マッチタイプ,表示回数,クリック数,費用,コンバージョン\n"
             "畳 張り替え,畳,一般,完全一致,100,10,\"1,200\",2\n"
             "畳 張り替え,畳,一般,フレーズ一致,50,5,600,1\n"
             "畳 張り替え,畳,一般,部分一致,10,1,90,0\n"
             "畳 張り替え,畳,賃貸,部分一致,7,1,80,0\n"
             "畳 diy,畳,一般,部分一致,20,2,300,0\n"
             "合計: 検索語句,,,,187,19,\"2,270\",3\n")

    def test_same_term_rows_are_summed(self):
        n, read = self.load(self.TERMS, "search_terms", "2026-12-29")
        self.assertEqual((n, read), (3, 5))
        r = self.rows("daily_search_term")
        self.assertEqual((r[0]["search_term"], r[0]["impressions"], r[0]["clicks"], r[0]["cost"], r[0]["conversions"]),
                         ("畳 張り替え", 160, 16, 1890.0, 3.0))
        self.assertEqual(sum(x["cost"] for x in r), 2270.0)   # 管理画面の合計と同じ

    def test_reimport_replaces(self):
        """同じ表を入れ直しても、2回分にならない"""
        self.load(self.TERMS, "search_terms", "2026-12-29")
        self.load(self.TERMS, "search_terms", "2026-12-29")
        self.assertEqual(sum(x["cost"] for x in self.rows("daily_search_term")), 2270.0)

    def test_days_stay_separate(self):
        self.load("日,検索語句,キャンペーン,広告グループ,表示回数,クリック数,費用,コンバージョン\n"
                  "2026-12-28,畳,A,B,1,1,10,0\n2026-12-28,畳,A,B,1,1,20,0\n2026-12-29,畳,A,B,1,1,40,0\n", "search_terms")
        self.assertEqual([(x["date"], x["cost"]) for x in self.rows("daily_search_term")], [("2026-12-28", 30.0), ("2026-12-29", 40.0)])

    def test_other_kinds(self):
        """デバイス別などに分けて書き出した表でも、行が消えない"""
        head = "日,キャンペーン,広告グループ,キーワード,マッチタイプ,デバイス,表示回数,クリック数,費用,コンバージョン\n"
        body = "2026-12-29,A,B,畳,完全一致,パソコン,10,1,100,1\n2026-12-29,A,B,畳,完全一致,スマートフォン,30,3,250,0.5\n"
        for kind, table in (("campaign", "daily_campaign"), ("keyword", "daily_keyword"), ("adgroup", "daily_adgroup")):
            self.assertEqual(self.load(head + body, kind), (1, 2), kind)
            r = self.rows(table)[-1]
            self.assertEqual((r["impressions"], r["clicks"], r["cost"], r["conversions"]), (40, 4, 350.0, 1.5), kind)

    def test_upsert_does_not_change_the_given_rows(self):
        con = db.connect(self.cfg.db)
        a = dict(date="2026-12-29", customer_id="1", campaign_id=1, geo_id=0, geo_name="", impressions=1, clicks=1, cost=5.0, conversions=0.0)
        rows = [a, dict(a, cost=7.0)]
        self.assertEqual(db.upsert(con, "daily_geo", rows), 1)
        self.assertEqual(db.one(con, "SELECT cost FROM daily_geo")["cost"], 12.0)
        self.assertEqual(a["cost"], 5.0)
        con.close()


if __name__ == "__main__":
    unittest.main()
