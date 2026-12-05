#!/usr/bin/env python3
"""Kurage 広告AI分析（kadsai）— MCP サーバー（stdio・読むだけ・2026-12-05）。

Claude Code / Claude Desktop / Codex などの AI から、kadsai が取り込んだ Google 広告の実績と、規則で出した指摘・提案を読む。
  - ads_report        … 日報（その日と直近7日の実績、前の期間との比較、指摘とその理由・直し方）
  - ads_campaigns     … キャンペーン別の実績（費用・クリック・コンバージョン・インプレッションシェアと、予算・順位で逃した割合）
  - ads_search_terms  … 実際に検索された言葉の実績（費用の多い順・成果ゼロだけにも絞れる）
  - ads_proposals     … 承認待ちの提案（除外キーワードの追加・日予算の変更・キーワードの停止など）と、その理由
データベース（設定の db）を読み取り専用で開き、日報と提案のファイルを読むだけ。取り込み・分析・通知・提案の承認や実行をする口は無い
（承認して実行するのは、人が画面か proposals --apply で行う）。呼び出しは outputs/mcp_log.jsonl に残す。

kadsai を置いたサーバーで動かす。登録（Claude Code・同じサーバーで使うとき）:
  claude mcp add kadsai -e KADSAI_CONFIG=/path/to/kadsai.json -- python3 /path/to/kadsai/kadsai_mcp.py
手元の PC から使うときは ssh 越しに: claude mcp add kadsai -- ssh <サーバー> python3 /path/to/kadsai/kadsai_mcp.py
AI の名前を記録に残すとき: -e KADSAI_AGENT=Claude
プロトコル: MCP stdio transport（JSON-RPC 2.0・1行1メッセージ）。
"""
import datetime as dt
import glob
import json
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from kadsai.config import Config  # noqa: E402

AGENT = os.environ.get("KADSAI_AGENT", "AI")[:60]
CFG = Config(os.environ.get("KADSAI_CONFIG") or os.path.join(ROOT, "kadsai.json"))
JST = dt.timezone(dt.timedelta(hours=9))


def _con():
    if not os.path.exists(CFG.db):
        raise ValueError(f"データベースがありません: {CFG.db}（python3 -m kadsai fetch を先に）")
    con = sqlite3.connect(f"file:{CFG.db}?mode=ro", uri=True, timeout=30)
    con.row_factory = sqlite3.Row
    return con


def _range(con, days):
    last = con.execute("SELECT max(date) FROM daily_campaign WHERE customer_id=?", (CFG.customer_id,)).fetchone()[0]
    if not last:
        raise ValueError("実績がまだありません（python3 -m kadsai fetch を先に）")
    d_to = dt.date.fromisoformat(last)
    return (d_to - dt.timedelta(days=days - 1)).isoformat(), last


def _days(a, default):
    return max(1, min(int(a.get("days") or default), 90))


def report(a):
    rd = os.path.join(CFG.outputs, "reports")
    dates = sorted(os.path.basename(p) for p in glob.glob(os.path.join(rd, "*")) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", os.path.basename(p)))
    if not dates:
        raise ValueError("日報がまだありません（python3 -m kadsai analyze を先に）")
    date = str(a.get("date") or dates[-1])
    if date not in dates:
        raise ValueError("その日の日報はありません。ある日: " + "・".join(dates[-10:]))
    d = json.load(open(os.path.join(rd, date, "findings.json"), encoding="utf-8"))
    return {"date": date, "account": CFG.raw.get("account_name"), "summary": d.get("summary"), "ai_summary": d.get("ai"),
            "findings": [{k: f.get(k) for k in ("severity", "title", "detail", "suggestion", "numbers")} for f in d.get("findings", [])],
            "note": "数字と指摘は規則で作ったもの。ai_summary は AI による言い換え（設定で有効なときだけ）。"}


def campaigns(a):
    con = _con()
    d_from, d_to = _range(con, _days(a, 7))
    rows = con.execute("""SELECT campaign_name, max(status) status, sum(cost) cost, sum(clicks) clicks, sum(impressions) impressions,
                          sum(conversions) conversions, avg(search_is) search_is, avg(lost_is_budget) lost_is_budget, avg(lost_is_rank) lost_is_rank,
                          max(budget) budget FROM daily_campaign WHERE customer_id=? AND date BETWEEN ? AND ? GROUP BY campaign_id ORDER BY cost DESC""",
                       (CFG.customer_id, d_from, d_to)).fetchall()
    con.close()
    r1 = lambda v: round(v, 3) if isinstance(v, float) else v
    return {"from": d_from, "to": d_to, "currency": CFG.raw.get("currency", "円"), "campaigns": [{k: r1(r[k]) for k in r.keys()} for r in rows]}


def search_terms(a):
    con = _con()
    d_from, d_to = _range(con, _days(a, 30))
    limit = max(1, min(int(a.get("limit") or 30), 200))
    having = "HAVING sum(conversions)=0 AND sum(cost)>0" if a.get("zero_conversion_only") else ""
    rows = con.execute(f"""SELECT search_term, sum(impressions) impressions, sum(clicks) clicks, sum(cost) cost, sum(conversions) conversions
                           FROM daily_search_term WHERE customer_id=? AND date BETWEEN ? AND ? GROUP BY search_term {having}
                           ORDER BY cost DESC, clicks DESC LIMIT ?""", (CFG.customer_id, d_from, d_to, limit)).fetchall()
    con.close()
    return {"from": d_from, "to": d_to, "search_terms": [dict(r) for r in rows]}


def proposals(a):
    p = os.path.join(CFG.outputs, "proposals", "proposals.json")
    items = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else []
    st = a.get("status") or "pending"
    if st != "all":
        items = [i for i in items if i.get("status") == st]
    return {"status": st, "proposals": [{k: i.get(k) for k in ("id", "date", "status", "kind", "params", "reason")} for i in items],
            "note": "提案は人が画面の「提案と承認」か `python3 -m kadsai proposals --apply <id>` で承認したときだけ実行される。この窓口からは承認できない。"}


S = lambda d: {"type": "string", "description": d}
DAYS = lambda n: {"type": "integer", "description": f"最後の取り込み日から何日分（既定{n}・最大90）"}
TOOLS = [
    {"name": "ads_report", "description": "日報。その日と直近7日の実績（費用・クリック・コンバージョン・1件あたり費用）と前の期間との比較、指摘（急な増減・成果ゼロの検索語・除外キーワードの衝突・予算負け・品質スコアなど）とその直し方。",
     "inputSchema": {"type": "object", "properties": {"date": S("日報の日付（YYYY-MM-DD・省略で最新）")}}},
    {"name": "ads_campaigns", "description": "キャンペーン別の実績（費用の多い順）。費用・クリック・表示・コンバージョン・インプレッションシェアと、予算・順位が理由で逃した割合、日予算。",
     "inputSchema": {"type": "object", "properties": {"days": DAYS(7)}}},
    {"name": "ads_search_terms", "description": "実際に検索された言葉の実績（費用の多い順）。除外の候補を考えるときに使う。",
     "inputSchema": {"type": "object", "properties": {"days": DAYS(30), "zero_conversion_only": {"type": "boolean", "description": "費用が出ていてコンバージョンが0の言葉だけ"},
                                                     "limit": {"type": "integer", "description": "件数（既定30・最大200）"}}}},
    {"name": "ads_proposals", "description": "分析が出した設定変更の提案（除外キーワードの追加・日予算の変更・キーワードの停止など）と理由。承認・実行はできない。",
     "inputSchema": {"type": "object", "properties": {"status": {"type": "string", "enum": ["pending", "applied", "rejected", "all"], "description": "既定 pending（承認待ち）"}}}},
]
FN = {"ads_report": report, "ads_campaigns": campaigns, "ads_search_terms": search_terms, "ads_proposals": proposals}


def log(name, args):
    try:
        os.makedirs(CFG.outputs, exist_ok=True)
        with open(os.path.join(CFG.outputs, "mcp_log.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": dt.datetime.now(JST).isoformat(timespec="seconds"), "agent": AGENT, "tool": name,
                                 "args": {k: str(v)[:40] for k, v in args.items()}}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def send(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            m = json.loads(line)
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        mid, method = m.get("id"), m.get("method", "")
        if mid is None:
            continue
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": (m.get("params") or {}).get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                "serverInfo": {"name": "kadsai", "version": "1.0.0"},
                "instructions": "Kurage 広告AI分析（Google 広告の実績を毎朝取り込み、規則で分析する）の記録を読むだけの窓口です。日報・キャンペーン別の実績・検索語・承認待ちの提案を読んで、どの語を除外するか、予算をどう配るかを考えるのに使います。取り込み・分析・通知・提案の承認や実行はできません。"}})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": mid, "result": {}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            p = m.get("params") or {}
            name, args = p.get("name", ""), p.get("arguments") or {}
            if name not in FN:
                send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": f"この道具は使えません: {name}"}], "isError": True}})
                continue
            log(name, args)
            try:
                text, err = json.dumps(FN[name](args), ensure_ascii=False, indent=1, default=str), False
            except (ValueError, KeyError, OSError, sqlite3.Error) as e:
                text, err = str(e), True
            send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}], "isError": err}})
        else:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}})


if __name__ == "__main__":
    main()
