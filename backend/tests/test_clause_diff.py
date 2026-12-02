"""条文差异处置视图测试

覆盖验收场景：
- 移动一条未改内容的条款（不新增处置项，但可从新条号定位旧证据）；
- 修改一项解除条件（单方解约→双向解除，生成语义复核清单并送审）；
- 留下只针对旧版原文的待确认外聘意见（适用依据冲突，可不予受理）；
- 从差异视图提交复核 → 审批不予受理 → 确认意见后再次办理同一差异 →
  审批通过进入用章修订范围；已通过项不得随重复清单再次送审。
"""
from __future__ import annotations

import os

import pytest

os.environ["WORKBENCH_DB"] = "runtime/test_workbench.sqlite3"

pytestmark = pytest.mark.usefixtures("clean_db")

OLD_CONTRACT_ID = 1
NEW_CONTRACT_ID = 4


def _build_view():
    from app.services.compare import CompareService

    return CompareService().build_clause_diff_view(OLD_CONTRACT_ID, NEW_CONTRACT_ID)


def test_clause_diff_view_moved_vs_changed():
    view = _build_view()
    assert "error" not in view, view

    kinds = {(p["kind"], p.get("old_number"), p.get("new_number")) for p in view["pairs"]}
    # 旧第4、5条整体后移为新第5、6条，正文未改
    assert ("moved", 4, 5) in kinds
    assert ("moved", 5, 6) in kinds
    # 旧第6条合同解除改为新第4条，条号变化且正文变化
    assert ("changed", 6, 4) in kinds
    # 无新增/删除，其余条文保持同条号无变化
    assert view["stats"]["moved"] == 2
    assert view["stats"]["changed"] == 1
    assert view["stats"]["added"] == 0
    assert view["stats"]["removed"] == 0

    # 移动与无变化不生成处置项，只有真正变化的一条进入语义复核清单
    keys = {d["key"] for d in view["dispositions"]}
    assert keys == {"old-6/new-4"}


def test_moved_clause_traces_old_evidence():
    from app.services.compare import CompareService

    view = _build_view()
    evidence = CompareService().trace_clause_evidence(view["compare_id"], 5)
    assert evidence["body_unchanged"] is True
    assert evidence["old_number"] == 4
    assert evidence["new_number"] == 5
    assert "争议解决" in evidence["old_text"]
    assert evidence["kind"] == "moved"


def test_moved_clause_cannot_be_submitted():
    from app.services.compare import CompareService

    view = _build_view()
    result = CompareService().submit_disposition_review(view["compare_id"], "old-4/new-5")
    assert result["ok"] is False
    assert "不新增处置项" in result["message"]


def test_changed_clause_semantic_checklist():
    view = _build_view()
    target = view["dispositions"][0]
    assert target["kind"] == "changed"
    assert "单方解约改为双向/协商解除" in target["semantic_tags"]
    assert target["risk_change"] == "风险降低"
    points = [item["point"] for item in target["review_checklist"]]
    assert any("双向对等" in p for p in points)
    assert any("旧意见不得冒充新版条文依据" in p for p in points)


def test_external_opinion_scoped_to_old_text_only():
    view = _build_view()
    pending = next(o for o in view["external_opinions"] if o["id"] == 2)
    assert pending["pending_confirmation"] is True
    assert pending["conflict_flag"] is True
    assert pending["related_old_numbers"] == [6]
    assert pending["not_new_clause"] is True
    assert "旧版" in pending["applicable_scope"]
    assert "不能冒充新版条文" in pending["scope_warning"]


def test_review_submission_links_source_texts_and_opinion_scope():
    from app.services.compare import CompareService
    from app.store import store

    view = _build_view()
    result = CompareService().submit_disposition_review(
        view["compare_id"], "old-6/new-4", external_opinion_id=2)
    assert result["ok"], result["message"]

    approval = result["approval"]
    assert approval["_source"] == "clause_diff"
    assert approval["_compare_id"] == view["compare_id"]
    assert approval["_disposition_key"] == "old-6/new-4"
    # 关联比对视图所用的两份原文
    assert approval["_base_contract_ref"]["id"] == OLD_CONTRACT_ID
    assert approval["_compare_contract_ref"]["id"] == NEW_CONTRACT_ID
    assert "单方解除" in approval["_old_text"]
    assert "协商一致" in approval["_new_text"]
    # 关联旧意见及其实际适用范围，且明确不构成新版条文
    opinion = approval["_external_opinion"]
    assert opinion["id"] == 2
    assert opinion["pending_confirmation"] is True
    assert opinion["not_new_clause"] is True
    assert "v1.0旧版第6条" in opinion["applicable_scope"]
    assert approval["_opinion_pending"] is True
    # 审批备注必须把适用范围与警告留给审批人
    assert "适用范围" in approval["备注说明"]
    assert "不予受理" in approval["备注说明"]
    assert store.rows("external_opinion")[1]["status"] == "待确认"


def test_acceptance_flow_reject_confirm_then_resubmit_and_approve():
    from app.services.approval import ApprovalService
    from app.services.compare import CompareService
    from app.store import store

    svc = CompareService()
    view = _build_view()
    compare_id = view["compare_id"]

    # 1) 马上从差异视图提交复核（意见尚待确认）
    first = svc.submit_disposition_review(
        compare_id, "old-6/new-4", external_opinion_id=2, remark="初次提交")
    assert first["ok"], first["message"]
    first_approval_id = first["approval"]["id"]

    # 重复点击提交不能生成第二张审批单
    duplicate = svc.submit_disposition_review(compare_id, "old-6/new-4", external_opinion_id=2)
    assert duplicate["ok"] is False
    approvals_for_diff = [
        a for a in store.rows("approval")
        if a.get("_disposition_key") == "old-6/new-4"
    ]
    assert len(approvals_for_diff) == 1

    # 2) 打开审批决定：因意见待确认且依据冲突，不予受理；不产生用章记录
    rejected, msg = ApprovalService().run_action(first_approval_id, "不予受理")
    assert rejected["status"] == "已撤回"
    assert rejected["流转状态"] == "不予受理"
    assert "不予受理" in msg
    assert not any(s.get("_approval_id") == first_approval_id for s in store.rows("stamp"))

    disposition = next(d for d in svc.get_diff_view(compare_id)["dispositions"]
                       if d["key"] == "old-6/new-4")
    assert disposition["resolution_status"] == "未解决"
    assert disposition["approval_result"] == "不予受理"

    # 3) 确认外聘意见（仍只针对旧版原文）
    confirmed = svc.confirm_external_opinion(2)
    assert confirmed["ok"]
    assert store.find("external_opinion", 2)["status"] == "已确认"

    # 4) 同一项差异补证后可以再次提交
    second = svc.submit_disposition_review(
        compare_id, "old-6/new-4", external_opinion_id=2, remark="意见已确认，补证再报")
    assert second["ok"], second["message"]
    second_approval_id = second["approval"]["id"]
    assert second_approval_id != first_approval_id

    # 5) 审批通过：差异进入可办理范围，并真实生成用章记录
    approved, _ = ApprovalService().run_action(second_approval_id, "审批通过")
    assert approved["status"] == "已确认"
    disposition = next(d for d in svc.get_diff_view(compare_id)["dispositions"]
                       if d["key"] == "old-6/new-4")
    assert disposition["resolution_status"] == "可办理"
    assert disposition["approval_result"] == "通过"

    stamps = [s for s in store.rows("stamp") if s.get("_approval_id") == second_approval_id]
    assert len(stamps) == 1
    assert "old-6/new-4" in stamps[0]["备注说明"]

    # 6) 已通过项不能随重新生成的清单再次送审
    svc.build_clause_diff_view(OLD_CONTRACT_ID, NEW_CONTRACT_ID)
    again = svc.submit_disposition_review(compare_id, "old-6/new-4")
    assert again["ok"] is False
    assert "已审批通过" in again["message"]
    # 视图重建后审批结论仍然保留
    retained = next(d for d in svc.get_diff_view(compare_id)["dispositions"]
                    if d["key"] == "old-6/new-4")
    assert retained["approval_result"] == "通过"
    assert retained["last_approval_id"] == second_approval_id


def test_unknown_opinion_is_rejected():
    from app.services.compare import CompareService

    view = _build_view()
    result = CompareService().submit_disposition_review(
        view["compare_id"], "old-6/new-4", external_opinion_id=999)
    assert result["ok"] is False
    assert "外聘意见 999 不存在" in result["message"]


def test_opinion_scope_must_cover_base_contract():
    from app.services.compare import CompareService
    from app.store import store

    view = _build_view()
    # 视图只关联适用范围覆盖合同#1的意见
    assert {o["id"] for o in view["external_opinions"]} == {1, 2}

    # 新登记一条仅适用于其他合同的意见，不能关联到本视图
    with store.edit("external_opinion"):
        rows = store.rows("external_opinion")
        rows.append({
            "id": 3, "status": "已确认", "pending": False, "abnormal": False,
            "律所名称": "无关律所", "出具日期": "2026-11-25",
            "法律意见": "仅就采购框架协议出具的意见",
            "引用条款": "第1条",
            "适用范围": "仅适用于采购框架协议（CONT-0003）",
            "登记编号": "EXTE-0003", "负责人": "王法务",
            "生效版本": "v1", "备注说明": "与合同#1无关",
        })

    regenerated = CompareService().build_clause_diff_view(OLD_CONTRACT_ID, NEW_CONTRACT_ID)
    assert {o["id"] for o in regenerated["external_opinions"]} == {1, 2}

    result = CompareService().submit_disposition_review(
        regenerated["compare_id"], "old-6/new-4", external_opinion_id=3)
    assert result["ok"] is False
    assert "不覆盖本视图旧版合同" in result["message"]


def test_missing_contract_text_returns_error():
    from app.services.compare import CompareService

    # 合同#3 没有条款文本，无法按原文核对
    result = CompareService().build_clause_diff_view(1, 3)
    assert "error" in result
    assert "合同条款文本" in result["error"]


def test_regeneration_persists_refreshed_snapshot_and_keeps_decisions():
    from app.services.compare import CompareService

    svc = CompareService()
    first = _build_view()
    compare_id = first["compare_id"]
    assert first["external_opinions"][1]["status"] == "待确认"

    # 确认外聘意见后重新生成视图
    assert svc.confirm_external_opinion(2)["ok"]
    svc.build_clause_diff_view(OLD_CONTRACT_ID, NEW_CONTRACT_ID)

    # 重新读出的持久化快照必须是新生成的（意见已确认），而不是旧快照
    reloaded = svc.get_diff_view(compare_id)
    opinion = next(o for o in reloaded["external_opinions"] if o["id"] == 2)
    assert opinion["status"] == "已确认"
    assert opinion["pending_confirmation"] is False

    # 同一对版本重复生成不会新建比对记录
    views = svc.list_diff_views()
    assert [v["compare_id"] for v in views] == [compare_id]
