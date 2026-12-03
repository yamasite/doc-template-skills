#!/usr/bin/env python3
"""doc-template-build 的模板自检脚本。

检查一份 Markdown 模板是否"可填"：槽位是否带约束、必填槽位是否有可执行占位、
占位是否含糊、字数上限是否可能装不下条件、示例是否标注、层级是否过深。

用法：
    python3 slot_lint.py template.md
    python3 slot_lint.py template.md --emit-slots slots.txt
    python3 slot_lint.py template.md --quiet

约定（与 SKILL.md 第 3 步一致）：
    槽位标题    ### T2 能力说明 〔必填｜≤80字｜容量:紧张｜溢出:本节备注〕
    表格槽位    〔表格 T5 参数表｜T5.1 参数名(必填)｜说明(必填,≤60字)｜行数≤20〕
    占位        〔待补充：谁提供什么，几条，什么粒度〕
    示例        > 示例，勿直接使用：……

退出码：0 通过（可能有警告）；1 有错误；2 无法读取输入。
"""

import argparse
import re
import sys

SLOT_HEADING = re.compile(r"^(#{2,6})\s+T(\d+)\s*(.*?)\s*〔(.+?)〕\s*$")
ANY_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
TABLE_SPEC = re.compile(r"^〔\s*表格\s+T(\d+)\s*(.*?)〕\s*$")
BARE_SPEC = re.compile(r"^〔(.+T\d+.*)〕\s*$")
HEADING_WITH_T = re.compile(r"^#{2,6}\s+T(\d+)(?=\s)")
LIMIT_CHARS = re.compile(r"[≤<]=?\s*(\d+)\s*字")
CAPACITY = re.compile(r"容量[:：]\s*(够用|紧张|不足)")
OVERFLOW = re.compile(r"溢出[:：]\s*(\S+)")
REQUIRED = re.compile(r"必填|选填")
COLUMN = re.compile(r"^T(\d+\.\d+)\s*(.+?)\((.+)\)$")
PLACEHOLDER = re.compile(r"〔待补充[:：]")
GUIDE = re.compile(r"^(本节回答|填[:：]|填写指引[:：])")
VAGUE = {
    r"此处填写": ("E", "占位含糊：写清谁提供什么、几条、什么粒度"),
    r"填写相关内容": ("E", "占位含糊：写清谁提供什么、几条、什么粒度"),
    r"相关内容即可": ("E", "占位含糊：写清谁提供什么、几条、什么粒度"),
    r"自行补充": ("E", "占位含糊：写清谁提供什么、几条、什么粒度"),
    r"按需填写": ("W", "占位偏含糊：说明判断依据"),
    r"\bTODO\b": ("E", "残留 TODO，交付前必须处理"),
    r"\bXXX\b": ("E", "残留 XXX 占位"),
    r"待完善": ("W", "占位含糊：写清缺什么"),
    r"待定(?!位)": ("W", "残留待定项，需在交付说明点名"),
}
REAL_NUMBER = [re.compile(r"\d+(?:\.\d+)?\s*%"), re.compile(r"\d{1,3},\d{3}"),
               re.compile(r"20\d{2}\s*年\s*\d{1,2}\s*月")]


class Report:
    def __init__(self):
        self.items = []

    def add(self, level, line, slot, msg):
        self.items.append((level, line, slot, msg))

    def errors(self):
        return [i for i in self.items if i[0] == "E"]

    def warns(self):
        return [i for i in self.items if i[0] == "W"]


def spec_tokens(spec):
    return [t.strip() for t in re.split(r"[｜|]", spec) if t.strip()]


def parse_columns(tokens, lineno=0):
    cols = []
    for t in tokens:
        c = COLUMN.match(t)
        if c:
            cols.append({"id": "T" + c.group(1), "name": c.group(2).strip(),
                         "spec": c.group(3), "line": lineno})
    return cols


def parse(path):
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")
    slots, headings = [], []
    in_fence = False
    for idx, raw in enumerate(lines, 1):
        line = raw.rstrip()
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = ANY_HEADING.match(line)
        if m:
            headings.append((idx, len(m.group(1)), m.group(2)))
        m = SLOT_HEADING.match(line)
        if m:
            spec = m.group(4).strip()
            if spec.startswith("表格"):
                spec = re.sub(r"^表格\s*[｜|]?\s*", "", spec)
                slots.append({"id": "T" + m.group(2), "name": m.group(3).strip(),
                              "spec": spec, "line": idx, "kind": "table",
                              "columns": parse_columns(spec_tokens(spec), idx), "body": []})
            else:
                slots.append({"id": "T" + m.group(2), "name": m.group(3).strip(),
                              "spec": spec, "line": idx, "kind": "section",
                              "columns": [], "body": []})
            continue
        m = TABLE_SPEC.match(line)
        if m:
            tokens = spec_tokens(m.group(2))
            name = tokens[0] if tokens and not COLUMN.match(tokens[0]) else "表格"
            slots.append({"id": "T" + m.group(1), "name": name, "spec": m.group(2),
                          "line": idx, "kind": "table",
                          "columns": parse_columns(tokens, idx), "body": []})
            continue
        if HEADING_WITH_T.match(line) and "〔" not in line:
            slots.append({"id": "T" + HEADING_WITH_T.match(line).group(1),
                          "name": line.lstrip("# ").strip(), "spec": "", "line": idx,
                          "kind": "section", "columns": [], "body": []})
    # 挂载正文：槽位标题到下一个标题之间的内容
    for s in slots:
        if s["kind"] != "section" or not s["spec"]:
            continue
        start = s["line"]
        body = []
        for idx, raw in enumerate(lines[start:], start + 1):
            if ANY_HEADING.match(raw.rstrip()):
                break
            body.append(raw.rstrip())
        s["body"] = body
    return lines, slots, headings


def check(lines, slots, headings, rep):
    seen = {}
    for s in slots:
        if s["id"] in seen:
            rep.add("E", s["line"], s["id"], "槽位编号重复")
        seen[s["id"]] = True
        tokens = spec_tokens(s["spec"]) if s["spec"] else []
        if not s["spec"]:
            rep.add("E", s["line"], s["id"], "缺少〔〕约束标注：必备性、约束、容量、指引")
            continue
        if not any(REQUIRED.search(t) for t in tokens):
            rep.add("E", s["line"], s["id"], "未声明必填/选填")
        cap = next((CAPACITY.search(t).group(1) for t in tokens if CAPACITY.search(t)), None)
        has_overflow = any(OVERFLOW.search(t) for t in tokens)
        if cap is None and s["kind"] != "table":
            rep.add("W", s["line"], s["id"], "未标容量档（够用/紧张/不足）")
        elif cap == "紧张" and not has_overflow:
            rep.add("E", s["line"], s["id"], "容量标为紧张但没有指定溢出位，下游无处可放")
        elif cap == "不足":
            rep.add("E", s["line"], s["id"], "容量不足以承载内容，应先拆槽位或放宽上限")
        limit = next((int(LIMIT_CHARS.search(t).group(1)) for t in tokens
                      if LIMIT_CHARS.search(t)), None)
        required = any("必填" in t for t in tokens)
        if limit is not None and limit < 25:
            rep.add("W", s["line"], s["id"],
                    f"上限 {limit} 字，可能写不清条件；承载限制/状态/单位的槽位不宜低于 25 字")
        if s["kind"] == "section" and required:
            body = "\n".join(s["body"])
            if not body.strip():
                rep.add("E", s["line"], s["id"], "空槽位：必填槽位既无内容也无〔待补充〕占位")
            elif not PLACEHOLDER.search(body):
                rep.add("E", s["line"], s["id"], "必填槽位没有〔待补充：…〕占位，填写者无从下手")
            if body.strip() and not any(GUIDE.match(b.strip()) for b in s["body"] if b.strip()):
                rep.add("W", s["line"], s["id"], "缺少填写指引行（本节回答：……）")
        if s["kind"] == "table":
            if not s["columns"]:
                rep.add("E", s["line"], s["id"], "表格槽位没有声明列（T5.1 列名(约束)）")
            for c in s["columns"]:
                if not REQUIRED.search(c["spec"]):
                    rep.add("E", c["line"], c["id"], "列未声明必填/选填")
            for t in spec_tokens(s["spec"]):
                if COLUMN.match(t) or t == s["name"]:
                    continue
                if any(k in t for k in ("行数", "容量", "溢出")) or t in ("必填", "选填", "表格"):
                    continue
                rep.add("E", s["line"], s["id"],
                        f"列定义无法解析：『{t}』需写成 T5.1 列名(必填,≤60字)")
            if not any("行数" in t for t in tokens):
                rep.add("W", s["line"], s["id"], "表格槽位未声明行数上限")

    if len(slots) < 4:
        rep.add("W", slots[0]["line"] if slots else 1, "-",
                f"槽位仅 {len(slots)} 个，可能过粗，下游无法判断填完没有")

    depth = max([h[1] for h in headings], default=0)
    if depth >= 5:
        rep.add("E", 1, "-", f"层级深至 {depth} 级，需压到三层以内")
    elif depth == 4:
        rep.add("W", 1, "-", "层级已达 4 级，检查是否可以把细节并入槽位正文")

    in_fence, in_example = False, False
    for idx, raw in enumerate(lines, 1):
        line = raw.rstrip()
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for pat, (lvl, msg) in VAGUE.items():
            if re.search(pat, line):
                rep.add(lvl, idx, "-", msg)
        is_example_block = line.startswith(">") and "示例" in line
        if is_example_block:
            in_example = True
            if "勿直接使用" not in line and "非真实" not in line:
                rep.add("W", idx, "-", "示例块未标『勿直接使用』")
            for pat in REAL_NUMBER:
                if pat.search(line):
                    rep.add("W", idx, "-", "示例中出现具体数字，容易被抄进成稿；改用 XX% / N 条")
                    break
            continue
        if in_example:
            if line.startswith(">"):
                for pat in REAL_NUMBER:
                    if pat.search(line):
                        rep.add("W", idx, "-",
                                "示例中出现具体数字，容易被抄进成稿；改用 XX% / N 条")
                        break
                continue
            in_example = False
        if "示例" in line and not line.lstrip().startswith("#"):
            rep.add("W", idx, "-", "出现『示例』但不在引用块内，检查是否已标『勿直接使用』")


def emit_slots(slots, path):
    rows = []
    for s in slots:
        rows.append(f"{s['id']} {s['name']}".strip())
        for c in s["columns"]:
            rows.append(f"{c['id']} {c['name']}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(rows) + "\n")
    return len(rows)


def main():
    ap = argparse.ArgumentParser(description="模板自检：槽位约束、占位、容量、示例")
    ap.add_argument("template")
    ap.add_argument("--emit-slots", metavar="PATH", help="导出槽位契约，供 refit 的 --slots 使用")
    ap.add_argument("--quiet", action="store_true", help="只输出结论")
    args = ap.parse_args()

    try:
        lines, slots, headings = parse(args.template)
    except OSError as exc:
        print(f"无法读取 {args.template}：{exc}", file=sys.stderr)
        return 2

    rep = Report()
    check(lines, slots, headings, rep)

    if not args.quiet:
        print(f"模板自检：{args.template}")
        req = sum(1 for s in slots if any('必填' in t for t in spec_tokens(s['spec'])))
        print(f"槽位 {len(slots)} 个（必填 {req} / 选填 {len(slots) - req}），"
              f"最大层级 {max([h[1] for h in headings], default=0)}")
        for level, line, slot, msg in rep.items:
            tag = "ERROR" if level == "E" else "WARN "
            print(f"  [{tag}] L{line} {slot} — {msg}")
        if not rep.items:
            print("  未发现问题。")

    if args.emit_slots:
        n = emit_slots(slots, args.emit_slots)
        print(f"槽位契约已导出：{args.emit_slots}（{n} 行）")

    e, w = len(rep.errors()), len(rep.warns())
    print(f"结果：{e} 个错误 / {w} 个警告 → {'通过' if e == 0 else '不通过'}")
    return 0 if e == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
