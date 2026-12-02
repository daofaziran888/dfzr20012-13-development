"""审批流程领域服务：审批通过后触发签章流程，关联修正建议或条文差异处置。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ApprovalService(BaseModuleService):
    MODULE = "approval"
    ENTITY = "审批节点"
    OPERATION_TERM = "审批通过"
    LIST_FIELDS = ["审批人", "审批意见", "审批时间", "流转状态", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["审批人", "审批意见", "审批时间"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    # 不予受理复用「已撤回」终态，具体含义记录在流转状态中
    ACTION_RULES = {
        "审批通过": "已确认",
        "不予受理": "已撤回",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录", "不予受理"]

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        """审批通过后自动创建签章记录；不予受理/撤回不产生用章范围。"""
        with store.edit(self.MODULE):
            entry, msg = super()._run_action(entry_id, action)
        if entry is None:
            return entry, msg

        if action == "审批通过":
            entry["流转状态"] = str(entry.get("流转状态", "")).replace("待审批", "已审批")
            self._sync_disposition(entry, passed=True)
            # 只有真实批准的差异才进入用章修订范围（独立事务，避免嵌套加锁）
            self._create_stamp_record(entry)
        elif action == "不予受理":
            entry["流转状态"] = "不予受理"
            entry["pending"] = True
            self._sync_disposition(entry, passed=False)
        return entry, msg

    def _sync_disposition(self, approval: dict[str, Any], *, passed: bool) -> None:
        """把审批决定回写到版本比对的差异处置视图（独立事务）。"""
        if approval.get("_source") != "clause_diff":
            return
        from app.services.compare import CompareService

        service = CompareService()
        with store.edit("compare"):
            service.apply_disposition_decision(
                approval["_compare_id"],
                approval["_disposition_key"],
                approval,
            )

    def _create_stamp_record(self, approval: dict[str, Any]) -> None:
        """审批通过后自动创建签章记录到签章管理模块。"""
        with store.edit("stamp"):
            stamp_rows = store.rows("stamp")
            max_id = max((int(row.get("id", 0)) for row in stamp_rows), default=0) + 1

            if approval.get("_source") == "clause_diff":
                scope_note = (
                    f"条文差异审批通过后自动生成签章申请\n"
                    f"关联审批：{approval.get('登记编号', '')}\n"
                    f"修订范围（仅限已批准差异）：{approval.get('_disposition_key', '')}\n"
                    f"新版合同：{approval.get('_compare_contract_ref', {}).get('name', '')}\n"
                    f"旧意见不得作为新版条文依据，用章范围以批准的新版原文为准"
                )
            else:
                scope_note = (
                    f"审批通过后自动生成签章申请\n"
                    f"关联审批：{approval.get('登记编号', '')}\n"
                    f"原修正建议：{approval.get('_replacement_code', '')}"
                )

            stamp_record = {
                "id": max_id,
                "签章类型": "合同专用章",
                "用章时间": approval.get("审批时间", ""),
                "用章人员": approval.get("审批人", ""),
                "审批单号": approval.get("登记编号", ""),
                "登记编号": f"STAM-{max_id:04d}",
                "负责人": approval.get("审批人", ""),
                "生效版本": approval.get("生效版本", ""),
                "备注说明": scope_note,
                "status": "草稿",
                "pending": True,
                "abnormal": False,
                "_approval_id": approval.get("id"),
                "_approval_code": approval.get("登记编号", ""),
            }
            stamp_rows.append(stamp_record)

    def get_approval_chain(self, replacement_id: int) -> list[dict[str, Any]]:
        """获取某个修正建议的审批流转链。"""
        rows = store.rows(self.MODULE)
        return sorted(
            [row for row in rows if row.get("_replacement_id") == replacement_id],
            key=lambda r: r.get("id", 0),
        )
