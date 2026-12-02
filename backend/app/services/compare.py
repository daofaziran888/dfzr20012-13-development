"""版本比对领域服务：比对合同新旧版本差异，与合同登记模块联动。

在字段比对之外提供「条文差异处置视图」：
- 依据两份确定的合同原文（合同登记的合同条款文本）逐条匹配；
- 仅条号移动、正文未改的条文不生成处置项，但保留新条号→旧证据的定位；
- 正文变化生成语义复核清单，可把未解决差异送审批；
- 送审关联视图所用原文、旧外聘意见及其实际适用范围，待确认意见会被显式标注；
- 同一差异补证后可再次送审，已审批通过的差异不会随重复生成的清单再次送审。
"""
from __future__ import annotations

from datetime import date
from difflib import unified_diff
from typing import Any

from app.services.base import BaseModuleService
from app.services.clause_diff import (
    build_clause_pairs,
    disposition_key,
    summarize,
)
from app.store import store

# 只有这些配对类型构成需要处置的差异；纯移动与无变化不生成处置项
ACTIONABLE_KINDS = ("changed", "added", "removed")
KIND_LABELS = {
    "changed": "条文内容变更",
    "moved": "条文移动（正文未改）",
    "unchanged": "无变化",
    "added": "新增条文",
    "removed": "删除条文",
}


class CompareService(BaseModuleService):
    MODULE = "compare"
    ENTITY = "比对记录"
    OPERATION_TERM = "确认比对"
    LIST_FIELDS = ["基准版本", "对比版本", "差异数量", "比对时间", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["基准版本", "对比版本", "差异数量"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认比对": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ------------------------------------------------------------------
    # 既有：字段级比对
    # ------------------------------------------------------------------
    def compare_contracts(self, base_contract_id: int, compare_contract_id: int) -> dict[str, Any]:
        """比对新旧两个合同版本的差异。

        从 contract 模块获取两个合同的字段信息（合同名称、签约主体、合同金额、
        签署日期、备注说明），逐字段比对差异。
        """
        base_contract = store.find("contract", base_contract_id)
        compare_contract = store.find("contract", compare_contract_id)

        if not base_contract or not compare_contract:
            return {"error": "合同不存在", "base_exists": base_contract is not None, "compare_exists": compare_contract is not None}

        # 比对的字段
        compare_fields = ["合同名称", "签约主体", "合同金额", "签署日期", "备注说明"]
        diffs: list[dict[str, Any]] = []
        diff_count = 0

        for field in compare_fields:
            base_val = str(base_contract.get(field, ""))
            comp_val = str(compare_contract.get(field, ""))
            if base_val != comp_val:
                diff_count += 1
                # 使用 difflib 生成详细的字符级差异
                base_lines = base_val.split("\n")
                comp_lines = comp_val.split("\n")
                diff_text = "\n".join(
                    unified_diff(
                        base_lines, comp_lines,
                        fromfile=f"基准版本.{field}",
                        tofile=f"对比版本.{field}",
                    )
                )
                diffs.append({
                    "field": field,
                    "base_value": base_val,
                    "compare_value": comp_val,
                    "diff": diff_text,
                })

        # 保存比对记录
        values = {
            "基准版本": f"合同#{base_contract_id}: {base_contract.get('合同名称', '')}",
            "对比版本": f"合同#{compare_contract_id}: {compare_contract.get('合同名称', '')}",
            "差异数量": diff_count,
        }
        entry_result, _ = self.create_entry(values)
        compare_result = entry_result if entry_result else {}

        return {
            "compare_id": compare_result.get("id") if isinstance(compare_result, dict) else None,
            "base_contract": {"id": base_contract_id, "name": base_contract.get("合同名称", "")},
            "compare_contract": {"id": compare_contract_id, "name": compare_contract.get("合同名称", "")},
            "diff_count": diff_count,
            "diffs": diffs,
        }

    def get_compare_history(self, contract_id: int) -> list[dict[str, Any]]:
        """获取某个合同的所有比对历史。"""
        rows = store.rows(self.MODULE)
        return sorted(
            [row for row in rows if f"合同#{contract_id}" in str(row.get("基准版本", ""))],
            key=lambda r: r.get("id", 0),
        )

    # ------------------------------------------------------------------
    # 新增：条文差异处置视图
    # ------------------------------------------------------------------
    def build_clause_diff_view(self, base_contract_id: int, compare_contract_id: int) -> dict[str, Any]:
        """依据两份确定的合同原文生成条文差异处置视图。

        重复对同一对版本生成时，复用既有处置项状态（送审记录、审批结果），
        已通过审批的差异不会被重置或再次送审。
        """
        base_contract = store.find("contract", base_contract_id)
        compare_contract = store.find("contract", compare_contract_id)
        if not base_contract or not compare_contract:
            return {"error": "合同不存在",
                    "base_exists": base_contract is not None,
                    "compare_exists": compare_contract is not None}
        if not str(base_contract.get("合同条款文本", "")).strip():
            return {"error": f"合同#{base_contract_id}缺少合同条款文本，无法按原文核对条文"}
        if not str(compare_contract.get("合同条款文本", "")).strip():
            return {"error": f"合同#{compare_contract_id}缺少合同条款文本，无法按原文核对条文"}

        pairs = build_clause_pairs(
            str(base_contract["合同条款文本"]),
            str(compare_contract["合同条款文本"]),
        )
        existing = self._find_clause_view(base_contract_id, compare_contract_id)
        prior_dispositions = (
            {item["key"]: item for item in existing.get("_dispositions", [])}
            if existing else {}
        )

        dispositions: list[dict[str, Any]] = []
        for pair in pairs:
            if pair["kind"] not in ACTIONABLE_KINDS:
                continue
            key = disposition_key(pair)
            prior = prior_dispositions.get(key, {})
            semantics = pair.get("semantics", {})
            review_points = semantics.get("review_points", []) if semantics else [
                "逐字比对新旧原文，确认变化范围与实际修改一致",
                "核对关联外聘意见的适用范围，旧意见不得冒充新版条文依据",
            ]
            dispositions.append({
                "key": key,
                "kind": pair["kind"],
                "kind_label": KIND_LABELS[pair["kind"]],
                "old_number": pair.get("old_number"),
                "new_number": pair.get("new_number"),
                "old_title": pair.get("old_title"),
                "new_title": pair.get("new_title"),
                "old_text": pair.get("old_text", ""),
                "new_text": pair.get("new_text", ""),
                "semantic_tags": semantics.get("semantic_tags", []) if semantics else [],
                "risk_change": semantics.get("risk_change", "需人工复核") if semantics else "需人工复核",
                "review_checklist": [
                    {"point": point, "checked": bool(prior.get("checked_points", {}).get(point))}
                    for point in review_points
                ],
                "resolution_status": prior.get("resolution_status", "未解决"),
                "last_approval_id": prior.get("last_approval_id"),
                "last_approval_code": prior.get("last_approval_code"),
                "approval_result": prior.get("approval_result"),
                "approval_round": prior.get("approval_round", 0),
            })

        stats = summarize(pairs)
        opinions = self._attach_opinions(pairs, base_contract_id, compare_contract_id)
        payload = {
            "base_contract": self._contract_ref(base_contract),
            "compare_contract": self._contract_ref(compare_contract),
            "base_text": base_contract["合同条款文本"],
            "compare_text": compare_contract["合同条款文本"],
            "pairs": [self._decorate_pair(pair) for pair in pairs],
            "dispositions": dispositions,
            "stats": stats,
            "external_opinions": opinions,
            "generated_at": date.today().isoformat(),
        }

        with store.edit(self.MODULE):
            # 事务会重新读出一份新对象，必须在事务内重新定位，
            # 否则修改事务外的旧引用不会被写回数据库
            rows = store.rows(self.MODULE)
            live_existing = next(
                (row for row in rows
                 if row.get("_view_kind") == "clause_diff"
                 and row.get("_base_contract_id") == base_contract_id
                 and row.get("_compare_contract_id") == compare_contract_id),
                None,
            )
            if live_existing is not None:
                live_existing["_diff_view"] = payload
                live_existing["_dispositions"] = dispositions
                live_existing["差异数量"] = stats["actionable"]
                live_existing["备注说明"] = (
                    f"条文差异处置视图：移动{stats['moved']}条、可处置差异{stats['actionable']}项"
                )
                compare_id = live_existing["id"]
            else:
                compare_id = self._persist_new_view(
                    rows, base_contract, compare_contract, payload, dispositions, stats)
            payload["compare_id"] = compare_id

        payload["compare_id"] = compare_id
        return payload

    def get_diff_view(self, compare_id: int) -> dict[str, Any] | None:
        """读取已保存的条文差异处置视图。"""
        entry = store.find(self.MODULE, compare_id)
        if entry is None or "_diff_view" not in entry:
            return None
        view = dict(entry["_diff_view"])
        view["compare_id"] = entry["id"]
        view["dispositions"] = entry.get("_dispositions", [])
        return view

    def list_diff_views(self) -> list[dict[str, Any]]:
        """列出所有已生成条文处置视图的比对记录。"""
        rows = store.rows(self.MODULE)
        return [
            {
                "compare_id": row["id"],
                "基准版本": row.get("基准版本", ""),
                "对比版本": row.get("对比版本", ""),
                "差异数量": row.get("差异数量", 0),
                "比对时间": row.get("比对时间", ""),
                "status": row.get("status", ""),
                "stats": row.get("_diff_view", {}).get("stats", {}),
            }
            for row in rows if "_diff_view" in row
        ]

    def trace_clause_evidence(self, compare_id: int, new_number: int) -> dict[str, Any]:
        """从新条号定位旧证据：条文移动时返回旧条号与旧原文。"""
        view = self.get_diff_view(compare_id)
        if view is None:
            return {"error": "差异处置视图不存在"}
        for pair in view["pairs"]:
            if pair.get("new_number") == new_number:
                return {
                    "compare_id": compare_id,
                    "new_number": new_number,
                    "new_title": pair.get("new_title"),
                    "new_text": pair.get("new_text"),
                    "old_number": pair.get("old_number"),
                    "old_title": pair.get("old_title"),
                    "old_text": pair.get("old_text"),
                    "kind": pair.get("kind"),
                    "kind_label": pair.get("kind_label"),
                    "body_unchanged": pair.get("kind") == "moved",
                    "evidence_note": pair.get("move_note", ""),
                }
        return {"error": f"新条号第{new_number}条在该视图中不存在"}

    def submit_disposition_review(
        self,
        compare_id: int,
        disposition_key_value: str,
        *,
        external_opinion_id: int | None = None,
        submitter: str = "",
        remark: str = "",
    ) -> dict[str, Any]:
        """把一项未解决差异送审批，并生成审批节点。

        守卫规则：
        - 仅可处置视图中的可办理差异（changed/added/removed），纯移动不送审；
        - 已审批通过的差异不允许随重复清单再次送审；
        - 同一差异已有在途审批（草稿/待确认）时不重复发起；
        - 关联外聘意见必须真实存在，并记录其适用范围；待确认意见会被标注，
          审批端可据此「不予受理」；意见仅作为旧原文证据，不冒充新版条文。
        """
        # 只读校验：视图、处置项、重复送审守卫、外聘意见适用性
        entry = store.find(self.MODULE, compare_id)
        if entry is None or "_diff_view" not in entry:
            return {"ok": False, "message": "差异处置视图不存在，请先基于两份合同原文生成视图"}
        target = next((d for d in entry.get("_dispositions", [])
                       if d["key"] == disposition_key_value), None)
        if target is None:
            return {"ok": False, "message": "该条文仅为条号移动或无变化，按规则不新增处置项，无需送审"}
        if target.get("approval_result") == "通过":
            return {"ok": False,
                    "message": "该差异已审批通过，不能随重复生成的清单再次发起审批"}
        if target.get("resolution_status") == "送审中" and target.get("last_approval_id"):
            approval = store.find("approval", target["last_approval_id"])
            if approval and approval.get("status") in ("草稿", "待确认"):
                return {"ok": False,
                        "message": f"该差异已有在途审批 {approval.get('登记编号', '')}，请勿重复提交"}

        opinion_block = self._resolve_opinion(external_opinion_id, entry.get("_base_contract_id"))
        if isinstance(opinion_block, dict) and opinion_block.get("error"):
            return {"ok": False, "message": opinion_block["error"]}

        # 事务一：创建审批节点（携带视图原文与意见适用范围）
        with store.edit("approval"):
            approval = self._create_disposition_approval(
                target=target, view=entry["_diff_view"], compare_id=compare_id,
                opinion_block=opinion_block, submitter=submitter, remark=remark,
            )

        # 事务二：回写比对视图的处置状态
        with store.edit(self.MODULE):
            live_entry = store.find(self.MODULE, compare_id)
            live_target = next(d for d in live_entry["_dispositions"]
                               if d["key"] == disposition_key_value)
            live_target["resolution_status"] = "送审中"
            live_target["last_approval_id"] = approval["id"]
            live_target["last_approval_code"] = approval["登记编号"]
            live_target["approval_round"] = int(live_target.get("approval_round", 0)) + 1
            live_target["approval_result"] = None
            live_entry["_diff_view"]["dispositions"] = live_entry["_dispositions"]

        fresh_approval = store.find("approval", approval["id"])
        return {"ok": True, "message": f"差异已送审，审批单号 {fresh_approval['登记编号']}",
                "approval": fresh_approval}

    def confirm_external_opinion(self, opinion_id: int) -> dict[str, Any]:
        """确认外聘意见：签收后意见状态变为已确认，适用范围随之锁定为旧版原文。"""
        with store.edit("external_opinion"):
            opinion = store.find("external_opinion", opinion_id)
            if opinion is None:
                return {"ok": False, "message": f"外聘意见 {opinion_id} 不存在"}
            if opinion.get("status") == "已确认":
                return {"ok": True, "message": "该意见此前已确认", "opinion": dict(opinion)}
            opinion["status"] = "已确认"
            opinion["pending"] = False
            opinion["abnormal"] = False
            snapshot = dict(opinion)
        return {"ok": True,
                "message": f"外聘意见 {snapshot.get('登记编号', '')} 已确认",
                "opinion": snapshot}

    # ------------------------------------------------------------------
    # 审批回调：由 ApprovalService 在审批决定落定后回调
    # ------------------------------------------------------------------
    def apply_disposition_decision(
        self, compare_id: int, disposition_key_value: str, approval: dict[str, Any]
    ) -> None:
        """把审批决定回写到差异处置项；通过后差异进入可办理（可用章修订）范围。

        由 ApprovalService 在其审批事务内调用，复用当前连接，不再另开事务。
        """
        entry = store.find(self.MODULE, compare_id)
        if entry is None:
            return
        for target in entry.get("_dispositions", []):
            if target["key"] != disposition_key_value:
                continue
            if approval.get("流转状态") == "不予受理":
                target["resolution_status"] = "未解决"
                target["approval_result"] = "不予受理"
            elif approval.get("status") == "已确认":
                target["resolution_status"] = "可办理"
                target["approval_result"] = "通过"
            else:
                target["resolution_status"] = "未解决"
                target["approval_result"] = "驳回"
            target["last_approval_id"] = approval.get("id", target.get("last_approval_id"))
            target["last_approval_code"] = approval.get("登记编号", target.get("last_approval_code"))
        if "_diff_view" in entry:
            entry["_diff_view"]["dispositions"] = entry.get("_dispositions", [])

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------
    def _persist_new_view(self, rows, base_contract, compare_contract, payload, dispositions, stats) -> int:
        max_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        entry = {
            "id": max_id,
            "基准版本": f"合同#{base_contract['id']}: {base_contract.get('合同名称', '')}",
            "对比版本": f"合同#{compare_contract['id']}: {compare_contract.get('合同名称', '')}",
            "差异数量": stats["actionable"],
            "比对时间": date.today().isoformat(),
            "登记编号": f"COMP-{max_id:04d}",
            "负责人": base_contract.get("负责人", ""),
            "生效版本": compare_contract.get("生效版本", ""),
            "备注说明": (
                f"条文差异处置视图：移动{stats['moved']}条、"
                f"可处置差异{stats['actionable']}项（纯条号移动不新增处置项）"
            ),
            "status": "待确认",
            "pending": True,
            "abnormal": False,
            "_view_kind": "clause_diff",
            "_base_contract_id": base_contract["id"],
            "_compare_contract_id": compare_contract["id"],
            "_diff_view": payload,
            "_dispositions": dispositions,
        }
        rows.append(entry)
        return max_id

    def _find_clause_view(self, base_contract_id: int, compare_contract_id: int) -> dict[str, Any] | None:
        rows = store.rows(self.MODULE)
        return next(
            (row for row in rows
             if row.get("_view_kind") == "clause_diff"
             and row.get("_base_contract_id") == base_contract_id
             and row.get("_compare_contract_id") == compare_contract_id),
            None,
        )

    @staticmethod
    def _contract_ref(contract: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": contract["id"],
            "name": contract.get("合同名称", ""),
            "code": contract.get("登记编号", ""),
            "version": contract.get("生效版本", ""),
            "party": contract.get("签约主体", ""),
        }

    @staticmethod
    def _decorate_pair(pair: dict[str, Any]) -> dict[str, Any]:
        decorated = dict(pair)
        decorated["kind_label"] = KIND_LABELS.get(pair["kind"], pair["kind"])
        if pair["kind"] == "moved":
            decorated["move_note"] = (
                f"正文未改，条号由第{pair['old_number']}条移动至第{pair['new_number']}条；"
                f"可凭新条号第{pair['new_number']}条回溯旧版第{pair['old_number']}条证据"
            )
        return decorated

    def _attach_opinions(
        self, pairs: list[dict[str, Any]], base_contract_id: int, compare_contract_id: int
    ) -> list[dict[str, Any]]:
        """外聘意见只按其实际适用范围关联，且只能指向旧版原文。"""
        base_contract = store.find("contract", base_contract_id)
        opinions = store.rows("external_opinion")
        attached: list[dict[str, Any]] = []
        old_numbers = {p.get("old_number") for p in pairs if p.get("old_number") is not None}
        for opinion in opinions:
            if not self._opinion_matches_contract(opinion, base_contract):
                continue
            scope = str(opinion.get("适用范围", ""))
            related_numbers = self._opinion_related_numbers(opinion, old_numbers)
            attached.append({
                "id": opinion["id"],
                "code": opinion.get("登记编号", ""),
                "law_firm": opinion.get("律所名称", ""),
                "issued_at": opinion.get("出具日期", ""),
                "opinion_text": opinion.get("法律意见", ""),
                "cited_clauses": opinion.get("引用条款", ""),
                "applicable_scope": scope,
                "status": opinion.get("status", ""),
                "pending_confirmation": opinion.get("status") != "已确认",
                "conflict_flag": bool(opinion.get("abnormal")),
                "related_old_numbers": related_numbers,
                "applies_to": f"合同#{base_contract_id}旧版原文",
                "not_new_clause": True,
                "scope_warning": (
                    "该意见尚待确认且适用依据存在冲突，仅可作为旧版原文的参考证据，"
                    "不能冒充新版条文，审批可不予受理"
                    if opinion.get("status") != "已确认"
                    else "该意见仅适用于旧版原文，不作为新版条文依据"
                ),
            })
        return attached

    @staticmethod
    def _opinion_matches_contract(opinion: dict[str, Any], contract: dict[str, Any] | None) -> bool:
        """判断意见的适用范围是否覆盖视图的旧版合同；未登记范围的历史意见保留待人工判断。"""
        if contract is None:
            return False
        scope = str(opinion.get("适用范围", ""))
        if not scope.strip():
            return True
        markers = [
            f"合同#{contract['id']}",
            str(contract.get("登记编号", "")),
            str(contract.get("合同名称", "")),
        ]
        return any(marker and marker in scope for marker in markers)

    @staticmethod
    def _opinion_related_numbers(opinion: dict[str, Any], old_numbers: set[int | None]) -> list[int]:
        import re

        found = [int(n) for n in re.findall(r"第\s*([0-9]+)\s*条", str(opinion.get("引用条款", "")))]
        return [n for n in found if n in old_numbers]

    def _resolve_opinion(
        self, external_opinion_id: int | None, base_contract_id: int | None
    ) -> dict[str, Any] | None:
        if not external_opinion_id:
            return None
        opinion = store.find("external_opinion", external_opinion_id)
        if opinion is None:
            return {"error": f"外聘意见 {external_opinion_id} 不存在，无法关联送审"}
        base_contract = (
            store.find("contract", base_contract_id) if base_contract_id is not None else None
        )
        if not self._opinion_matches_contract(opinion, base_contract):
            return {
                "error": (
                    f"外聘意见 {opinion.get('登记编号', external_opinion_id)} 的适用范围"
                    f"（{opinion.get('适用范围', '未登记')}）不覆盖本视图旧版合同，"
                    "不能作为该差异的关联依据"
                )
            }
        return {
            "id": opinion["id"],
            "code": opinion.get("登记编号", ""),
            "law_firm": opinion.get("律所名称", ""),
            "opinion_text": opinion.get("法律意见", ""),
            "cited_clauses": opinion.get("引用条款", ""),
            "applicable_scope": opinion.get("适用范围", ""),
            "status": opinion.get("status", ""),
            "pending_confirmation": opinion.get("status") != "已确认",
            "conflict_flag": bool(opinion.get("abnormal")),
            "not_new_clause": True,
        }

    def _create_disposition_approval(
        self, *, target, view, compare_id: int, opinion_block, submitter: str, remark: str
    ) -> dict[str, Any]:
        """在审批事务内追加审批节点，携带视图原文与意见适用范围。

        由 submit_disposition_review 的 store.edit("approval") 包裹调用，
        这里直接向当前事务的 approval 记录列表追加，不再另开事务。
        """
        approval_rows = store.rows("approval")
        max_id = max((int(row.get("id", 0)) for row in approval_rows), default=0) + 1
        pending_opinion = bool(opinion_block and opinion_block.get("pending_confirmation"))
        note_lines = [
            f"差异处置送审：差异标识 {target['key']}（{target['kind_label']}）",
            f"旧版条文：{target.get('old_title') or '（旧版无对应条文）'}",
            f"新版条文：{target.get('new_title') or '（新版已删除）'}",
            f"语义变化：{'、'.join(target.get('semantic_tags', [])) or target.get('risk_change', '需人工复核')}",
            "审批须按语义复核清单逐项核对新旧条文原文。",
        ]
        if opinion_block:
            note_lines.append(
                f"关联外聘意见：{opinion_block['code']}（{opinion_block['law_firm']}），"
                f"适用范围：{opinion_block['applicable_scope']}；"
                f"意见仅针对旧版原文，不构成新版条文。"
            )
            if pending_opinion:
                note_lines.append("警告：该外聘意见尚待确认且适用依据存在冲突，可决定不予受理。")
        if remark:
            note_lines.append(f"补证说明：{remark}")

        approval = {
            "id": max_id,
            "审批人": submitter or "张法务",
            "审批意见": "",
            "审批时间": "",
            "流转状态": "待审批",
            "登记编号": f"APPR-{max_id:04d}",
            "负责人": submitter or "张法务",
            "生效版本": view["compare_contract"].get("version", ""),
            "备注说明": "\n".join(note_lines),
            "status": "草稿",
            "pending": True,
            "abnormal": False,
            "_source": "clause_diff",
            "_compare_id": compare_id,
            "_disposition_key": target["key"],
            "_base_contract_id": view["base_contract"]["id"],
            "_compare_contract_id": view["compare_contract"]["id"],
            "_base_contract_ref": view["base_contract"],
            "_compare_contract_ref": view["compare_contract"],
            "_old_text": target.get("old_text", ""),
            "_new_text": target.get("new_text", ""),
            "_review_checklist": target.get("review_checklist", []),
            "_external_opinion": opinion_block,
            "_opinion_pending": pending_opinion,
        }
        approval_rows.append(approval)
        return approval
