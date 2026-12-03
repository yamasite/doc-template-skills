#!/usr/bin/env python3
"""覆盖检查：确认按模板重排后的成稿没有悄悄丢掉源文档中的受保护信息。

用法：
    python3 coverage_check.py source.md output.md
    python3 coverage_check.py source.md output.md --slots slots.txt
    python3 coverage_check.py source.md output.md --json

退出码：0 = 未发现缺项；1 = 有缺项需人工确认；2 = 输入或环境错误。

脚本只做机械比对，报出的缺项可能是等价换算（500 ms 写成 0.5 秒）或位置调整，
需人工复核后再判定是否真的丢失。支持 .md/.txt/.html/.docx（.docx 需 python-docx）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from decimal import Decimal, InvalidOperation
from html import unescape
from pathlib import Path

TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".rst", ".text"}

URL_RE = re.compile(r"https?://[^\s<>\"'）)】]+")
CODE_RE = re.compile(r"`([^`\n]{1,80})`")
VERSION_RE = re.compile(r"[vV]?\d+\.\d+\.\d+(?:\.\d+)*")
DATE_RE = re.compile(
    r"\d{4}\s*[-/年]\s*\d{1,2}\s*[-/月]\s*\d{1,2}\s*日?"
    r"|\d{4}年\d{1,2}月"
)

UNITS = [
    "%", "％", "毫秒", "微秒", "纳秒", "秒", "分钟", "小时", "天", "日", "周", "个月", "月", "年",
    "万元", "亿元", "元", "美元", "MB/s", "GB/s", "MB", "GB", "KB", "TB", "kB",
    "ms", "us", "ns", "px", "pt", "bp", "dpi",
    "次", "条", "项", "个", "人", "台", "页", "篇", "行", "倍", "核", "vCPU",
]
UNITS.sort(key=len, reverse=True)
UNIT_ALT = "|".join(re.escape(u) for u in UNITS)
NUM_RE = re.compile(r"(-?\d+(?:,\d{3})*(?:\.\d+)?)(?:\s*(%s))?" % UNIT_ALT)

PROMPT_RE = re.compile(r"^[$#>]\s+")
CMD_RE = re.compile(
    r"^(npm|npx|pnpm|yarn|pip|pip3|poetry|uv|git|curl|wget|docker|kubectl|helm|"
    r"cd|ls|cat|ssh|scp|brew|apt|apt-get|python|python3|node|go|cargo|make|"
    r"mvn|gradle|export|source|java|deno|bun|terraform|aws|gcloud)\b"
)

IDENT_RES = [
    re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\b"),  # snake_case
    re.compile(r"\b[a-z][a-z0-9]*[A-Z][A-Za-z0-9]*\b"),  # camelCase
    re.compile(r"\b[A-Z][A-Z0-9_]{2,}\b"),  # ALL_CAPS
]

NEG_MARKERS = [
    "不得", "不能", "不可", "禁止", "不支持", "无法", "未验证", "未上线", "未发布",
    "未覆盖", "仅限", "仅支持", "仅当", "除非", "不包括", "不保证", "不推荐",
    "不建议", "不允许", "不兼容", "尚未", "不含", "除外", "只有在", "唯一",
]

STATUS_MARKERS = [
    "部分支持", "待验证", "已验证", "已废弃", "受限", "实验性", "预览版", "内测",
    "灰度", "测试中", "待补充", "待确认", "已知问题", "风险", "限制",
]


def read_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in TEXT_SUFFIXES:
        return path.read_text(encoding="utf-8", errors="replace")
    if suffix in {".html", ".htm"}:
        raw = path.read_text(encoding="utf-8", errors="replace")
        raw = re.sub(r"<script[\s\S]*?</script>", " ", raw, flags=re.I)
        raw = re.sub(r"<style[\s\S]*?</style>", " ", raw, flags=re.I)
        raw = re.sub(r"<[^>]+>", " ", raw)
        return unescape(raw)
    if suffix == ".docx":
        try:
            from docx import Document  # type: ignore
        except ImportError:
            sys.exit(
                "读取 .docx 需要 python-docx：pip install python-docx；"
                "或先把文档转成 .md/.txt 再检查。"
            )
        doc = Document(str(path))
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                parts.append("\t".join(cell.text for cell in row.cells))
        return "\n".join(parts)
    if suffix == ".pdf":
        sys.exit("PDF 请先用 pdftotext 或 pdf 技能转成文本，再运行本脚本。")
    sys.exit(f"不支持的文件类型：{suffix}（支持 .md/.txt/.html/.docx）")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return (
        text.replace("\u00a0", " ")
        .replace("\u3000", " ")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )


def canon_number(raw: str) -> str:
    try:
        value = Decimal(raw.replace(",", ""))
    except InvalidOperation:
        return raw
    normalized = value.normalize()
    return format(normalized, "f")


def canon_date(raw: str) -> str:
    cleaned = re.sub(r"[年月]", "-", raw)
    cleaned = cleaned.replace("日", "").replace(" ", "")
    parts = [p for p in re.split(r"[-/]", cleaned) if p]
    try:
        return "-".join(str(int(p)) for p in parts)
    except ValueError:
        return cleaned


def url_token(raw: str) -> str:
    return raw.rstrip(".,;:!?，。；：！？、）)】]」』\"'")


def mask(text: str, pattern: re.Pattern, transform=None, collector=None) -> str:
    def _replace(match: re.Match) -> str:
        value = match.group(0)
        token = transform(value) if transform else value
        if collector is not None and token:
            collector.append(token)
        return " " * len(value)

    return pattern.sub(_replace, text)


def extract_numbers(text: str):
    tokens = []
    for match in NUM_RE.finditer(text):
        raw, unit = match.group(1), match.group(2) or ""
        if not unit and match.start() > 0 and re.match(r"[A-Za-z_]", text[match.start() - 1]):
            continue  # GPT-4、S1 这类标识里的数字不算独立数值
        unit_norm = unicodedata.normalize("NFKC", unit).lower()
        canon = canon_number(raw)
        digits = raw.replace(",", "").split(".")[0]
        strict = bool(unit_norm) or len(digits) >= 3 or "." in raw
        tokens.append((canon + unit_norm, strict))
    return tokens


def extract_commands(text: str):
    commands = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if re.match(r"#{1,6}\s", stripped) or stripped.startswith(">"):
            continue  # Markdown 标题和引用块不是命令
        had_prompt = bool(PROMPT_RE.match(stripped))
        if had_prompt:
            stripped = PROMPT_RE.sub("", stripped).strip()
        if not stripped:
            continue
        if had_prompt or CMD_RE.match(stripped):
            if "://" in stripped or stripped.startswith("#"):
                continue
            commands.append(re.sub(r"\s+", " ", stripped))
    return commands


def extract_identifiers(text: str):
    found = []
    for pattern in IDENT_RES:
        found.extend(m.group(0) for m in pattern.finditer(text))
    return found


def count_markers(text: str, markers) -> Counter:
    lowered = text.lower()
    return Counter({m: lowered.count(m.lower()) for m in markers if lowered.count(m.lower())})


def check_multiset(source_tokens, output_tokens, strict_flags):
    src = Counter(source_tokens)
    out = Counter(output_tokens)
    missing = []
    for token, count in (src - out).items():
        missing.append(
            {
                "token": token,
                "source": count,
                "output": out.get(token, 0),
                "strict": strict_flags.get(token, True),
            }
        )
    missing.sort(key=lambda item: (-item["source"], item["token"]))
    return missing


def read_slots(path: Path) -> list[str]:
    slots = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = re.sub(r"^[#*\->\s]+", "", line).strip()
        line = re.sub(r"^[0-9]+[.)、]\s*", "", line).strip()
        if line:
            slots.append(line)
    return slots


def squash(text: str) -> str:
    return re.sub(r"\s+", "", normalize(text))


def category_stats(total: int, missing: int) -> dict:
    covered = max(total - missing, 0)
    return {
        "total": total,
        "covered": covered,
        "missing": missing,
        "rate": (covered / total) if total else 1.0,
    }


def build_coverage(stats: dict) -> dict:
    total = sum(item["total"] for item in stats.values())
    covered = sum(item["covered"] for item in stats.values())
    rate = (covered / total) if total else 1.0
    return {
        "total": total,
        "covered": covered,
        "missing": total - covered,
        "rate": rate,
        "categories": stats,
    }


def build_report(source_path: Path, output_path: Path, slots_path: Path | None) -> dict:
    source_raw = read_text(source_path)
    output_raw = read_text(output_path)
    source = normalize(source_raw)
    output = normalize(output_raw)

    urls: list[str] = []
    codes: list[str] = []
    versions: list[str] = []
    dates: list[str] = []

    source_work = mask(source, URL_RE, url_token, urls)
    source_work = mask(source_work, CODE_RE, lambda s: s.strip("`").strip(), codes)
    source_work = mask(
        source_work,
        VERSION_RE,
        lambda s: s.lstrip("vV"),
        versions,
    )
    source_work = mask(source_work, DATE_RE, canon_date, dates)
    number_tokens = extract_numbers(source_work)
    number_flags = {}
    for token, strict in number_tokens:
        number_flags[token] = number_flags.get(token, False) or strict

    out_urls: list[str] = []
    out_codes: list[str] = []
    out_versions: list[str] = []
    out_dates: list[str] = []

    output_work = mask(output, URL_RE, url_token, out_urls)
    output_work = mask(output_work, CODE_RE, lambda s: s.strip("`").strip(), out_codes)
    output_work = mask(output_work, VERSION_RE, lambda s: s.lstrip("vV"), out_versions)
    output_work = mask(output_work, DATE_RE, canon_date, out_dates)
    out_numbers = extract_numbers(output_work)

    commands = extract_commands(source)
    out_commands = set(extract_commands(output))
    flat_output = re.sub(r"\s+", " ", output)

    identifiers = extract_identifiers(source)
    out_flat = re.sub(r"\s+", " ", output)

    missing_numbers = [
        item for item in check_multiset([t for t, _ in number_tokens], [t for t, _ in out_numbers], number_flags)
    ]
    missing_urls = [item for item in check_multiset(urls, out_urls, {u: True for u in urls})]
    missing_codes = [item for item in check_multiset(codes, out_codes, {c: True for c in codes})]
    missing_versions = [
        item for item in check_multiset(versions, out_versions, {v: True for v in versions})
    ]
    missing_dates = [item for item in check_multiset(dates, out_dates, {d: True for d in dates})]
    missing_commands = [cmd for cmd in commands if cmd not in out_commands and cmd not in flat_output]
    missing_identifiers = check_multiset(
        identifiers, extract_identifiers(output), {i: True for i in identifiers}
    )

    source_neg = count_markers(source, NEG_MARKERS)
    output_neg = count_markers(output, NEG_MARKERS)
    missing_neg = [
        {"token": marker, "source": count, "output": output_neg.get(marker, 0)}
        for marker, count in (source_neg - output_neg).items()
    ]
    source_status = count_markers(source, STATUS_MARKERS)
    output_status = count_markers(output, STATUS_MARKERS)
    missing_status = [
        {"token": marker, "source": count, "output": output_status.get(marker, 0)}
        for marker, count in (source_status - output_status).items()
    ]

    slot_report = {"checked": [], "missing": []}
    if slots_path:
        slots = read_slots(slots_path)
        slot_report["checked"] = slots
        output_squashed = squash(output)
        slot_report["missing"] = [slot for slot in slots if squash(slot) not in output_squashed]

    strict_missing_numbers = [item for item in missing_numbers if item["strict"]]
    warn_numbers = [item for item in missing_numbers if not item["strict"]]

    hard = {
        "数值与单位": strict_missing_numbers,
        "URL": missing_urls,
        "命令行": missing_commands,
        "版本号": missing_versions,
        "日期": missing_dates,
        "限定与否定": missing_neg,
        "状态词": missing_status,
        "模板槽位": slot_report["missing"],
    }
    warn = {
        "未带单位的数值": warn_numbers,
        "代码标识": missing_codes,
        "变量与常量名": missing_identifiers,
    }

    total_hard = sum(len(v) for v in hard.values())
    total_warn = sum(len(v) for v in warn.values())

    coverage_stats = {
        "数值与单位": category_stats(len(number_tokens), sum(item["source"] for item in missing_numbers)),
        "日期": category_stats(len(dates), sum(item["source"] for item in missing_dates)),
        "版本号": category_stats(len(versions), sum(item["source"] for item in missing_versions)),
        "URL": category_stats(len(urls), sum(item["source"] for item in missing_urls)),
        "命令行": category_stats(len(commands), len(missing_commands)),
        "代码标识": category_stats(len(codes), sum(item["source"] for item in missing_codes)),
        "限定与否定": category_stats(sum(source_neg.values()), sum(item["source"] for item in missing_neg)),
        "状态词": category_stats(sum(source_status.values()), sum(item["source"] for item in missing_status)),
    }
    if slots_path:
        coverage_stats["模板槽位"] = category_stats(
            len(slot_report["checked"]), len(slot_report["missing"])
        )

    return {
        "source": str(source_path),
        "output": str(output_path),
        "source_chars": len(source_raw),
        "output_chars": len(output_raw),
        "ok": total_hard == 0,
        "coverage": build_coverage(coverage_stats),
        "hard": hard,
        "warnings": warn,
        "totals": {"hard": total_hard, "warn": total_warn},
        "note": "缺项可能是等价换算或位置调整，需人工确认后再判定是否丢失。",
    }


def format_item(item) -> str:
    if isinstance(item, str):
        return item
    return f"{item['token']}（源 {item['source']} 次 → 成稿 {item['output']} 次）"


def print_report(report: dict) -> None:
    print("覆盖检查")
    print(f"源文档：{report['source']}（{report['source_chars']} 字）")
    print(f"成稿：{report['output']}（{report['output_chars']} 字）")
    print()

    coverage = report["coverage"]
    print(
        f"信息完整度：{coverage['rate'] * 100:.1f}%"
        f"（{coverage['covered']}/{coverage['total']} 项受保护信息）"
    )
    for name, stats in coverage["categories"].items():
        if stats["total"] and stats["rate"] < 1.0:
            print(
                f"  · {name} {stats['rate'] * 100:.1f}%"
                f"（缺 {stats['missing']}/{stats['total']}）"
            )
    print()

    for category, items in report["hard"].items():
        if not items:
            continue
        print(f"[缺失] {category} — {len(items)} 项")
        for item in items[:40]:
            print(f"  · {format_item(item)}")
        if len(items) > 40:
            print(f"  · 其余 {len(items) - 40} 项略")
        print()

    for category, items in report["warnings"].items():
        if not items:
            continue
        print(f"[待确认] {category} — {len(items)} 项")
        for item in items[:40]:
            print(f"  · {format_item(item)}")
        if len(items) > 40:
            print(f"  · 其余 {len(items) - 40} 项略")
        print()

    hard_total = report["totals"]["hard"]
    warn_total = report["totals"]["warn"]
    if report["ok"]:
        print(f"结论：PASS（完整度 100%，{warn_total} 项待确认）")
    else:
        print(f"结论：FAIL（{hard_total} 项硬缺项，{warn_total} 项待确认）")
    print(report["note"])


def main() -> int:
    parser = argparse.ArgumentParser(description="检查按模板重排后的成稿是否丢掉源文档的受保护信息。")
    parser.add_argument("source", type=Path, help="源文档路径")
    parser.add_argument("output", type=Path, help="成稿路径")
    parser.add_argument("--slots", type=Path, help="模板槽位清单，每行一个槽位名称")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出")
    args = parser.parse_args()

    for path in [args.source, args.output] + ([args.slots] if args.slots else []):
        if not path.exists():
            print(f"找不到文件：{path}", file=sys.stderr)
            return 2

    report = build_report(args.source, args.output, args.slots)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_report(report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
