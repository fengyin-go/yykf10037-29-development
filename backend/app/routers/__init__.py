"""业务路由汇总：通用资源路由 + 跨模块协同路由 + 撤站交接路由。"""
from __future__ import annotations

from app.routers import cross_module, resource, station_handover

ROUTERS = [resource, cross_module, station_handover]
