import os
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_campaign (
  date TEXT, customer_id TEXT, campaign_id INTEGER, campaign_name TEXT, status TEXT, channel TEXT,
  budget REAL, impressions INTEGER, clicks INTEGER, cost REAL, conversions REAL, conv_value REAL,
  search_is REAL, lost_is_budget REAL, lost_is_rank REAL,
  PRIMARY KEY (date, customer_id, campaign_id));
CREATE TABLE IF NOT EXISTS daily_adgroup (
  date TEXT, customer_id TEXT, campaign_id INTEGER, adgroup_id INTEGER, adgroup_name TEXT, status TEXT,
  impressions INTEGER, clicks INTEGER, cost REAL, conversions REAL,
  PRIMARY KEY (date, customer_id, adgroup_id));
CREATE TABLE IF NOT EXISTS daily_keyword (
  date TEXT, customer_id TEXT, campaign_id INTEGER, adgroup_id INTEGER, criterion_id INTEGER,
  keyword TEXT, match_type TEXT, status TEXT, quality_score INTEGER,
  first_page_cpc REAL, top_page_cpc REAL, cpc_bid REAL,
  impressions INTEGER, clicks INTEGER, cost REAL, conversions REAL,
  PRIMARY KEY (date, customer_id, adgroup_id, criterion_id));
CREATE TABLE IF NOT EXISTS daily_search_term (
  date TEXT, customer_id TEXT, campaign_id INTEGER, adgroup_id INTEGER, search_term TEXT, status TEXT,
  impressions INTEGER, clicks INTEGER, cost REAL, conversions REAL,
  PRIMARY KEY (date, customer_id, adgroup_id, search_term));
CREATE TABLE IF NOT EXISTS daily_ad (
  date TEXT, customer_id TEXT, campaign_id INTEGER, adgroup_id INTEGER, ad_id INTEGER, ad_type TEXT,
  status TEXT, headline TEXT, final_url TEXT,
  impressions INTEGER, clicks INTEGER, cost REAL, conversions REAL,
  PRIMARY KEY (date, customer_id, ad_id));
CREATE TABLE IF NOT EXISTS daily_hour (
  date TEXT, customer_id TEXT, campaign_id INTEGER, hour INTEGER,
  impressions INTEGER, clicks INTEGER, cost REAL, conversions REAL,
  PRIMARY KEY (date, customer_id, campaign_id, hour));
CREATE TABLE IF NOT EXISTS daily_geo (
  date TEXT, customer_id TEXT, campaign_id INTEGER, geo_id INTEGER, geo_name TEXT,
  impressions INTEGER, clicks INTEGER, cost REAL, conversions REAL,
  PRIMARY KEY (date, customer_id, campaign_id, geo_id));
CREATE TABLE IF NOT EXISTS negative_keyword (
  customer_id TEXT, level TEXT, campaign_id INTEGER, adgroup_id INTEGER, criterion_id INTEGER,
  keyword TEXT, match_type TEXT, list_name TEXT,
  PRIMARY KEY (customer_id, level, campaign_id, adgroup_id, criterion_id));
CREATE TABLE IF NOT EXISTS fetch_log (
  fetched_at TEXT, customer_id TEXT, date_from TEXT, date_to TEXT, source TEXT, rows TEXT);
"""


def connect(path):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)   # 初めての取り込み（CSV など）で出力の置き場がまだ無くても作る
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


METRICS = ("impressions", "clicks", "cost", "conversions", "conv_value")


def merge(con, table, rows):
    """同じ主キーの行を1行にまとめる（表示回数・クリック・費用・成果は足し、ほかは後の行の空でない値）。
    マッチタイプ別・デバイス別などに分かれた表では、同じ日・同じ検索語が何行も来る。まとめずに入れると最後の1行だけが残る。"""
    keys = [r["name"] for r in con.execute(f"PRAGMA table_info({table})") if r["pk"]]
    out = {}
    for r in rows:
        k = tuple(r[c] for c in keys)
        if k not in out:
            out[k] = dict(r)
            continue
        m = out[k]
        for c, v in r.items():
            if c in METRICS:
                m[c] = (m[c] or 0) + (v or 0)
            elif v not in (None, ""):
                m[c] = v
    return list(out.values())


def upsert(con, table, rows):
    """1回に渡した行の中の重なりは足し合わせ、前に入れた同じ主キーの行は置き換える。戻り値は入れた行の数。"""
    if not rows:
        return 0
    rows = merge(con, table, rows)
    cols = list(rows[0].keys())
    sql = f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
    con.executemany(sql, [[r[c] for c in cols] for r in rows])
    return len(rows)


def q(con, sql, params=()):
    return [dict(r) for r in con.execute(sql, params).fetchall()]


def one(con, sql, params=()):
    r = con.execute(sql, params).fetchone()
    return dict(r) if r else None
