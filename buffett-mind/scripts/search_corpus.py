#!/usr/bin/env python3
"""Search the bundled compilation with SQLite FTS5. No network or dependencies."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

DB = Path(__file__).resolve().parents[1] / "resources" / "corpus.sqlite"
SECTIONS = ("letters", "partnership", "unpublished", "meetings", "opeds", "notes", "interviews")
ORDERS = {
    "latest": "d.year DESC, score, d.start_line",
    "oldest": "d.year, score, d.start_line",
    "relevance": "score, d.year DESC, d.start_line",
}
PERIODS = (("早期（≤1985）", 1951, 1985), ("中期（1986–2010）", 1986, 2010),
           ("晚期（≥2011）", 2011, 9999))
LABELS = {"letters": "Letter", "partnership": "Partnership Letter",
          "unpublished": "Unpublished Letter", "meetings": "Meeting",
          "opeds": "Op-Ed", "notes": "Note", "interviews": "Interview"}
OPEN, CLOSE, ELLIPSIS = "\x01", "\x02", "\x03"


def integer_at_least_one(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("必须是正整数")
    return n


def options():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--query", required=True, help='FTS5，例如 \'"owner earnings" OR "intrinsic value"\'')
    p.add_argument("--section", choices=("all", *SECTIONS), default="all")
    p.add_argument("--year-min", type=int, default=1951)
    p.add_argument("--year-max", type=int, default=9999)
    p.add_argument("--sort", choices=ORDERS, default="latest",
                   help="默认 latest。演化模式在各年代桶内使用同一排序。")
    p.add_argument("--evolution", action="store_true")
    p.add_argument("--limit", type=integer_at_least_one, default=8, help="每个结果组的最大行数")
    p.add_argument("--snippet-chars", type=integer_at_least_one, default=600)
    args = p.parse_args()
    if args.year_min > args.year_max:
        p.error("--year-min 不能大于 --year-max")
    if not args.query.strip():
        p.error("--query 不能为空")
    return args


def hits(db, args, low, high):
    section_clause = "" if args.section == "all" else "AND d.section = ?"
    params = [OPEN, CLOSE, ELLIPSIS, max(6, min(64, args.snippet_chars // 6)),
              args.query, max(low, args.year_min), min(high, args.year_max)]
    if section_clause:
        params.append(args.section)
    params.append(args.limit)
    order = ORDERS[args.sort]
    return db.execute(f"""
        SELECT d.*, bm25(corpus, 3.0, 1.0) as score,
               snippet(corpus, 1, ?, ?, ?, ?) AS excerpt
        FROM corpus JOIN documents d ON d.rowid = corpus.rowid
        WHERE corpus MATCH ? AND d.year BETWEEN ? AND ? {section_clause}
        ORDER BY {order}
        LIMIT ?
    """, params).fetchall()


def excerpt_location(row, budget):
    marked = row["excerpt"]
    core = marked.replace(OPEN, "").replace(CLOSE, "").strip(ELLIPSIS)
    content = row["content"]
    offset = content.find(core) if core else -1
    has_mark = OPEN in marked
    if offset < 0 or not has_mark:
        excerpt = core or content
        return excerpt.strip()[:budget], None
    lead = int(marked.startswith(ELLIPSIS))
    hit = marked.index(OPEN) - lead
    end_hit = marked.index(CLOSE) - lead - 1
    padding = max(0, budget - (end_hit - hit))
    left = min(max(0, hit - padding // 2), max(0, len(core) - budget))
    right = min(len(core), left + budget)
    lead_ellipsis = left > 0 or bool(lead)
    tail_ellipsis = right < len(core) or marked.endswith(ELLIPSIS)
    if budget > 4:
        right -= int(lead_ellipsis) + int(tail_ellipsis)
    excerpt = core[left:max(left+1, right)].strip().replace("\n\n", "\n")
    if budget > 4:
        excerpt = ("…" if lead_ellipsis else "") + excerpt + ("…" if tail_ellipsis else "")
    search_line = row["start_line"] + content.count("\n", 0, offset + hit)
    return excerpt, search_line


def print_hits(rows, args):
    if not rows:
        print("无命中")
    for row in rows:
        label = ("Munger Supplement" if row["kind"] == "supplement"
                 else LABELS[row["section"]])
        print(f'[{row["year"]} {label}] {row["title"]} | {row["author"]}')
        snippet, line = excerpt_location(row, args.snippet_chars)
        span = f'L{row["start_line"]}–L{row["end_line"]}'
        location = f" · 片段首个命中 L{line}" if line is not None else " · 标题或正文范围"
        print(f"Warren Buffett Compilation.md {span}{location}\n{snippet}\n")


def main():
    args = options()
    if not DB.is_file():
        print(
            f"未找到本地原文索引库（{DB}）。开源仓库出于体积与版权合规不含 20 MB 原著数据库；"
            "无本地索引时请直接基于 references/*.md 使用本技能，严禁编造原话。",
            file=sys.stderr,
        )
        return 2
    try:
        with closing(sqlite3.connect(f"{DB.as_uri()}?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            if args.evolution:
                for period, low, high in PERIODS:
                    print(f"## {period}")
                    print_hits(hits(db, args, low, high), args)
            else:
                print_hits(hits(db, args, args.year_min, args.year_max), args)
    except sqlite3.Error as error:
        print(f"检索失败：{error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
