"""外聘意见领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class ExternalOpinionService(BaseModuleService):
    MODULE = "external_opinion"
    ENTITY = "意见书"
    OPERATION_TERM = "签收意见"
    ACTION_HOLD = None
    LIST_FIELDS = ["律所名称", "出具日期", "法律意见", "引用条款", "适用范围", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["律所名称", "出具日期", "法律意见"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"签收意见": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
