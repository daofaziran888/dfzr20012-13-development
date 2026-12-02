"""条文差异处置视图接口：生成视图、定位旧证据、送审与外聘意见确认。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.schemas import ActionResult
from app.services.compare import CompareService

router = APIRouter(prefix="/api/compare", tags=["条文差异处置"])


class DiffViewPayload(BaseModel):
    base_contract_id: int
    compare_contract_id: int


class ReviewPayload(BaseModel):
    disposition_key: str
    external_opinion_id: int | None = None
    submitter: str = ""
    remark: str = ""


class OpinionPayload(BaseModel):
    opinion_id: int


def _result(payload: dict[str, Any]) -> ActionResult:
    ok = bool(payload.get("ok", True)) and "error" not in payload
    message = payload.get("message") or payload.get("error") or "操作完成"
    return ActionResult(ok=ok, message=message, entry=None if not ok else payload)


@router.post("/clause-diff/views", response_model=ActionResult)
def build_diff_view(payload: DiffViewPayload) -> ActionResult:
    """基于两份确定的合同原文生成（或重新生成）条文差异处置视图。"""
    data = CompareService().build_clause_diff_view(
        payload.base_contract_id, payload.compare_contract_id)
    return _result(data)


@router.get("/clause-diff/views")
def list_diff_views() -> dict[str, Any]:
    return {"items": CompareService().list_diff_views()}


@router.get("/clause-diff/views/{compare_id}")
def get_diff_view(compare_id: int) -> dict[str, Any]:
    view = CompareService().get_diff_view(compare_id)
    if view is None:
        return {"ok": False, "message": "差异处置视图不存在或尚未生成"}
    return view


@router.get("/clause-diff/views/{compare_id}/evidence/{new_number}")
def trace_evidence(compare_id: int, new_number: int) -> dict[str, Any]:
    """从新条号定位旧证据（条文移动回溯）。"""
    return CompareService().trace_clause_evidence(compare_id, new_number)


@router.post("/clause-diff/views/{compare_id}/reviews", response_model=ActionResult)
def submit_review(compare_id: int, payload: ReviewPayload) -> ActionResult:
    """从差异视图把一项未解决差异提交复核送审。"""
    data = CompareService().submit_disposition_review(
        compare_id,
        payload.disposition_key,
        external_opinion_id=payload.external_opinion_id,
        submitter=payload.submitter,
        remark=payload.remark,
    )
    return ActionResult(
        ok=bool(data.get("ok")),
        message=data.get("message", ""),
        entry=data.get("approval"),
    )


@router.post("/external-opinions/confirm", response_model=ActionResult)
def confirm_opinion(payload: OpinionPayload) -> ActionResult:
    """确认一条尚待确认的外聘意见。"""
    data = CompareService().confirm_external_opinion(payload.opinion_id)
    return ActionResult(
        ok=bool(data.get("ok")),
        message=data.get("message", ""),
        entry=data.get("opinion"),
    )
