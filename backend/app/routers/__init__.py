"""业务路由汇总：条文差异专用路由先注册，通用资源路由兜底。"""
from __future__ import annotations

from app.routers import diff_view, resource

# diff_view 含 /api/compare/clause-diff/... 固定路径，必须排在通配资源路由之前
ROUTERS = [diff_view, resource]
