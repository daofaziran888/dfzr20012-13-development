"""条文差异引擎：解析两份确定的合同原文，按条号/正文匹配条文并归类差异。

只依据传入的两份合同原文核对，不做猜测：
- 正文完全相同且条号相同 → unchanged（无变化，不生成处置项）
- 正文完全相同但条号变化 → moved（条文移动，不新增处置项，保留新条号→旧证据的定位关系）
- 正文发生变化 → changed（语义复核清单项，需要差异处置）
- 仅在一侧出现 → added / removed
"""
from __future__ import annotations

import re
from typing import Any

# 条号前缀：第1条 / 第十条 / 第 12 条 ……
_CLAUSE_HEAD = re.compile(r"^\s*第\s*([0-9]+|[一二三四五六七八九十百零〇]+)\s*条")
# 匹配用的归一化空白
_SPACE = re.compile(r"\s+")

# 单方解除语义：一方可以不经协商、随时/任意地单方解除
_UNILATERAL_PATTERNS = [
    re.compile(r"(甲方|乙方|卖方|买方|委托方|受托方).{0,12}(有权|可以).{0,8}(随时|任意|单方).{0,8}(解除|终止)"),
    re.compile(r"(单方|任意|随时).{0,6}(解除|终止)"),
]
# 双向/协商解除语义
_BILATERAL_PATTERNS = [
    re.compile(r"(双方|甲乙双方|经.{0,6}协商).{0,12}(协商一致)?(可以)?(解除|终止)"),
    re.compile(r"(提前|预先).{0,4}[0-9一二三四五六七八九十]+\s*日.{0,8}(书面)?通知"),
]


def _norm_number(raw: str) -> int:
    """把条号统一成整数，阿拉伯数字直接转，中文数字逐位解析。"""
    if raw.isdigit():
        return int(raw)
    digits = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    if "百" in raw:
        total = 0
        hundred, _, rest = raw.partition("百")
        total += digits.get(hundred, 1) * 100
        if "十" in rest:
            ten, _, one = rest.partition("十")
            total += (digits[ten] if ten else 1) * 10 + digits.get(one, 0)
        elif rest:
            total += digits.get(rest, 0)
        return total
    if "十" in raw:
        ten, _, one = raw.partition("十")
        return (digits[ten] if ten else 1) * 10 + digits.get(one, 0)
    return digits.get(raw, 0)


def parse_clauses(text: str) -> list[dict[str, Any]]:
    """把整份合同原文拆成条文列表：[{number, title, body, raw}]。"""
    clauses: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in str(text or "").splitlines():
        match = _CLAUSE_HEAD.match(line)
        if match:
            if current is not None:
                clauses.append(current)
            number = _norm_number(match.group(1))
            title = line.strip()
            body = line[match.end():].lstrip(" ：:。.").strip()
            current = {"number": number, "title": title, "body": body, "raw": line.strip()}
        elif current is not None and line.strip():
            current["body"] = f"{current['body']} {line.strip()}".strip()
            current["raw"] = f"{current['raw']} {line.strip()}".strip()
    if current is not None:
        clauses.append(current)
    return clauses


def _normalize_body(body: str) -> str:
    """正文归一化：去除全部空白与句末标点差异，用于判断内容是否真的变化。"""
    return _SPACE.sub("", str(body or "")).strip("。.;；，,")


def _is_unilateral(text: str) -> bool:
    return any(pattern.search(text) for pattern in _UNILATERAL_PATTERNS)


def _is_bilateral(text: str) -> bool:
    return any(pattern.search(text) for pattern in _BILATERAL_PATTERNS)


def analyze_semantics(old_body: str, new_body: str) -> dict[str, Any]:
    """对一对发生正文变化的条文做语义分析，输出风险变化与复核要点。"""
    old_unilateral = _is_unilateral(old_body)
    new_bilateral = _is_bilateral(new_body)
    semantic_tags: list[str] = []
    risk_change = "需人工复核"
    if old_unilateral and new_bilateral:
        semantic_tags.append("单方解约改为双向/协商解除")
        risk_change = "风险降低"
    elif old_unilateral:
        semantic_tags.append("单方解除权表述调整")
        risk_change = "需人工复核"

    review_points: list[str] = []
    if "单方解约改为双向/协商解除" in semantic_tags:
        review_points.append("核对新版是否取消任意单方解除权，改为双方协商或重大违约前提")
        review_points.append("核对通知期、书面通知与违约责任承担是否双向对等")
    review_points.append("逐字比对新旧原文，确认变化范围仅限所述语义，无其他夹带修改")
    review_points.append("核对关联外聘意见的适用范围，旧意见不得冒充新版条文依据")

    return {
        "semantic_tags": semantic_tags,
        "risk_change": risk_change,
        "review_points": review_points,
        "old_unilateral": old_unilateral,
        "new_bilateral": new_bilateral,
    }


def build_clause_pairs(base_text: str, compare_text: str) -> list[dict[str, Any]]:
    """匹配两份合同原文的条文，输出按新条号排序的配对结果。

    匹配顺序（必须先认正文、后认条号，否则移动条文会被误判为内容变更）：
    1. 条号相同且归一化正文相同 → unchanged；
    2. 条号不同但归一化正文相同 → moved（条文移动，不生成处置项）；
    3. 剩余同条号配对 → changed（正文确实变化）；
    4. 两侧仍未配对的条文 → added / removed。
    """
    old_clauses = parse_clauses(base_text)
    new_clauses = parse_clauses(compare_text)
    old_by_number = {c["number"]: c for c in old_clauses}
    new_by_number = {c["number"]: c for c in new_clauses}

    pairs: list[dict[str, Any]] = []
    matched_old: set[int] = set()
    matched_new: set[int] = set()

    def make_pair(kind: str, old_clause: dict[str, Any] | None,
                  new_clause: dict[str, Any] | None) -> dict[str, Any]:
        old_clause = old_clause or {}
        new_clause = new_clause or {}
        pair = {
            "kind": kind,
            "old_number": old_clause.get("number"),
            "new_number": new_clause.get("number"),
            "old_title": old_clause.get("title"),
            "new_title": new_clause.get("title"),
            "old_text": old_clause.get("raw", ""),
            "new_text": new_clause.get("raw", ""),
            "old_body": old_clause.get("body", ""),
            "new_body": new_clause.get("body", ""),
        }
        if kind == "moved":
            pair["move_note"] = (
                f"正文未改，条号由第{old_clause['number']}条移动至第{new_clause['number']}条"
            )
        if kind == "changed":
            pair["semantics"] = analyze_semantics(
                old_clause.get("body", ""), new_clause.get("body", ""))
        return pair

    # 第一轮：同条号且同正文 → unchanged
    for number, new_clause in new_by_number.items():
        old_clause = old_by_number.get(number)
        if old_clause is None:
            continue
        if _normalize_body(old_clause["body"]) == _normalize_body(new_clause["body"]):
            matched_old.add(number)
            matched_new.add(number)
            pairs.append(make_pair("unchanged", old_clause, new_clause))

    # 第二轮：正文相同但条号变化 → moved
    for new_clause in new_clauses:
        if new_clause["number"] in matched_new:
            continue
        moved = next(
            (c for c in old_clauses
             if c["number"] not in matched_old
             and _normalize_body(c["body"]) == _normalize_body(new_clause["body"])),
            None,
        )
        if moved is not None:
            matched_old.add(moved["number"])
            matched_new.add(new_clause["number"])
            pairs.append(make_pair("moved", moved, new_clause))

    # 第三轮：剩余条文按先后顺序对齐（条号可能已变化）→ changed
    remaining_old = [c for c in old_clauses if c["number"] not in matched_old]
    remaining_new = [c for c in new_clauses if c["number"] not in matched_new]
    for old_clause, new_clause in zip(remaining_old, remaining_new):
        matched_old.add(old_clause["number"])
        matched_new.add(new_clause["number"])
        pairs.append(make_pair("changed", old_clause, new_clause))

    # 第四轮：两侧漏网的条文 → added / removed
    for new_clause in new_clauses:
        if new_clause["number"] not in matched_new:
            matched_new.add(new_clause["number"])
            pairs.append(make_pair("added", None, new_clause))
    for old_clause in old_clauses:
        if old_clause["number"] not in matched_old:
            pairs.append(make_pair("removed", old_clause, None))

    return sorted(pairs, key=lambda p: (p["new_number"] is None, p["new_number"] or 0, p["old_number"] or 0))


def disposition_key(pair: dict[str, Any]) -> str:
    """稳定的差异处置标识：同一对条文重复生成视图时保持不变。"""
    old_no = pair.get("old_number")
    new_no = pair.get("new_number")
    return f"old-{old_no or 'x'}/new-{new_no or 'x'}"


def summarize(pairs: list[dict[str, Any]]) -> dict[str, int]:
    """统计各类配对数量；moved 与 unchanged 不计入待处置差异。"""
    counts = {"moved": 0, "changed": 0, "unchanged": 0, "added": 0, "removed": 0}
    for pair in pairs:
        counts[pair["kind"]] = counts.get(pair["kind"], 0) + 1
    counts["actionable"] = counts["changed"] + counts["added"] + counts["removed"]
    return counts
