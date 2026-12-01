"""失联站点撤站交接路由：登记待撤站、在途回执、备用站、替补接手、回收与拆除。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.services.station_handover import station_handover_service

router = APIRouter(prefix="/api/station-handover", tags=["撤站交接"])


class LetterPayload(BaseModel):
    tower_id: int
    original_equipment: str
    handler: str
    lost_reason: str | None = None


class LostReasonPayload(BaseModel):
    reason: str


class AckPayload(BaseModel):
    tower_id: int
    sender: str
    payload: str | None = None


class DeliverPayload(BaseModel):
    late: bool = False


class BackupPayload(BaseModel):
    tower_id: int
    backup_equipment: str
    quantity: int = Field(gt=0)
    crew: str


class ReliefPayload(BaseModel):
    tower_id: int
    relief_crew: str
    equipment: str


class RecoveryPayload(BaseModel):
    equipment: str
    quantity: int = Field(gt=0)
    note: str | None = None


class ReissuePayload(BaseModel):
    quantity: int = Field(gt=0)


class DismantlePayload(BaseModel):
    recovery_result: str


@router.post("/letters")
def register_letter(payload: LetterPayload) -> dict[str, Any]:
    """登记待撤站并开具撤站交接函（记录原设备和待办经办人）。"""
    return station_handover_service.register_pending_dismantle(
        payload.tower_id,
        payload.original_equipment,
        payload.handler,
        payload.lost_reason or "",
    )


@router.get("/letters")
def list_letters() -> dict[str, Any]:
    items = station_handover_service.list_letters()
    return {"items": items, "total": len(items)}


@router.get("/letters/{letter_id}")
def get_letter(letter_id: int) -> dict[str, Any]:
    return station_handover_service.get_letter(letter_id)


@router.post("/towers/{tower_id}/contact-lost")
def mark_lost(tower_id: int, payload: LostReasonPayload) -> dict[str, Any]:
    """通信保障登记站点失联，必须写明失联原因。"""
    return station_handover_service.mark_contact_lost(tower_id, payload.reason)


@router.post("/towers/{tower_id}/contact-restored")
def restore_contact(tower_id: int) -> dict[str, Any]:
    """通信恢复，中断后撤站流程可继续处理。"""
    return station_handover_service.restore_contact(tower_id)


@router.post("/acknowledgements")
def submit_ack(payload: AckPayload) -> dict[str, Any]:
    """原班提交撤离确认；同一次在途确认重复提交只记一次。"""
    receipt, duplicated = station_handover_service.submit_evacuation_ack(
        payload.tower_id, payload.sender, payload.payload
    )
    return {"receipt": receipt, "duplicated": duplicated}


@router.get("/acknowledgements")
def list_acks(tower_id: int | None = None) -> dict[str, Any]:
    items = station_handover_service.list_receipts(tower_id)
    return {"items": items, "total": len(items)}


@router.post("/acknowledgements/{receipt_id}/delivery")
def deliver_ack(receipt_id: int, payload: DeliverPayload) -> dict[str, Any]:
    """回执送达（可标迟到）；空回包不得记成已拆除，迟到仍保留实际发出人。"""
    return station_handover_service.deliver_ack(receipt_id, payload.late)


@router.post("/backup-towers")
def deploy_backup(payload: BackupPayload) -> dict[str, Any]:
    """备用设备临时新建备用通信站撑起覆盖。"""
    return station_handover_service.deploy_backup(
        payload.tower_id, payload.backup_equipment, payload.quantity, payload.crew
    )


@router.post("/relief-supports")
def dispatch_relief(payload: ReliefPayload) -> dict[str, Any]:
    """派出替补支撑班（技术支撑记录）。"""
    return station_handover_service.dispatch_relief(
        payload.tower_id, payload.relief_crew, payload.equipment
    )


@router.post("/letters/{letter_id}/verification")
def verify_letter(letter_id: int) -> dict[str, Any]:
    """技术支撑核对撤站交接函。"""
    return station_handover_service.verify_handoff_letter(letter_id)


@router.post("/letters/{letter_id}/takeover")
def takeover(letter_id: int) -> dict[str, Any]:
    """核对通过后替补班办理接手，接手后才可确认原站设备去向。"""
    return station_handover_service.handle_takeover(letter_id)


@router.post("/letters/{letter_id}/recoveries")
def confirm_recovery(letter_id: int, payload: RecoveryPayload) -> dict[str, Any]:
    """确认原站设备回收成功，回收设备进入可再次领用池。"""
    return station_handover_service.confirm_recovery(
        letter_id, payload.equipment, payload.quantity, payload.note or ""
    )


@router.get("/letters/{letter_id}/reissuable-pool")
def reissuable_pool(letter_id: int) -> dict[str, Any]:
    """可再次领用设备只与已确认回收数量有关。"""
    return station_handover_service.reissuable_pool(letter_id)


@router.post("/letters/{letter_id}/reissues")
def reissue(letter_id: int, payload: ReissuePayload) -> dict[str, Any]:
    """从回收池重新领用备用设备。"""
    return station_handover_service.reissue_equipment(letter_id, payload.quantity)


@router.post("/letters/{letter_id}/dismantle")
def dismantle(letter_id: int, payload: DismantlePayload) -> dict[str, Any]:
    """技术支撑执行撤出，通信保障凭实际回收结果结束原站。"""
    return station_handover_service.execute_dismantle(letter_id, payload.recovery_result)


@router.get("/towers/{tower_id}/snapshot")
def snapshot(tower_id: int) -> dict[str, Any]:
    """核对原站、替补站与可再次领用的设备各是什么。"""
    return station_handover_service.scenario_snapshot(tower_id)
