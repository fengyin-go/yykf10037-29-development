"""失联站点撤站交接领域服务。

承载通信保障（comm_tower）与技术支撑（tech_support）之间的撤站协同工作流：

- 站点失联时先登记「待撤站」，凭撤站交接函冻结原设备与经办人，站点原地继续保障；
- 原班的撤离确认走在途回执：重复提交只记一次，空回包不能记成已拆除，
  迟到回执仍保留实际发出人；
- 备用设备临时新建备用通信站撑起覆盖；替补班以技术支撑记录到场，
  只有核对交接函后才能办理接手，接手后才允许确认原站设备去向；
- 回收成功的设备进入可再次领用池，备用设备重新领用数量只与已确认回收数量有关；
- 通信保障凭实际回收结果结束原站：失联未恢复或回收结果为空都不能拆除。

工作流台账保存在本服务单例内，通信站/技术支撑记录仍写入全局内存仓库，
这样通用资源接口与跨模块查询能看到备用站和替补支撑。
"""
from __future__ import annotations

from typing import Any

from app.store import store


class HandoverError(Exception):
    """撤站交接流程的业务校验错误，路由层统一转成 400。"""


class StationHandoverService:
    """撤站交接编排：交接函、在途回执、备用站、替补支撑与设备回收池。"""

    def __init__(self) -> None:
        self._letters: dict[int, dict[str, Any]] = {}
        self._receipts: dict[int, dict[str, Any]] = {}
        self._letter_seq = 0
        self._receipt_seq = 0

    # ------------------------------------------------------------------
    # 测试与运维辅助
    # ------------------------------------------------------------------
    def reset(self) -> None:
        """清空交接台账（通信站等业务表数据由全局仓库管理，不在此清理）。"""
        self._letters.clear()
        self._receipts.clear()
        self._letter_seq = 0
        self._receipt_seq = 0

    # ------------------------------------------------------------------ 查询
    def list_letters(self) -> list[dict[str, Any]]:
        return list(self._letters.values())

    def get_letter(self, letter_id: int) -> dict[str, Any]:
        letter = self._letters.get(letter_id)
        if letter is None:
            raise HandoverError(f"撤站交接函 {letter_id} 不存在")
        return letter

    def list_receipts(self, tower_id: int | None = None) -> list[dict[str, Any]]:
        receipts = list(self._receipts.values())
        if tower_id is not None:
            receipts = [r for r in receipts if r["tower_id"] == tower_id]
        return receipts

    def _open_letter(self, tower_id: int) -> dict[str, Any] | None:
        """找到该通信站尚未结束（未拆除）的交接函。"""
        for letter in self._letters.values():
            if letter["tower_id"] == tower_id and not letter["dismantled"]:
                return letter
        return None

    def _tower(self, tower_id: int) -> dict[str, Any]:
        tower = store.find("comm_tower", tower_id)
        if tower is None:
            raise HandoverError(f"通信站 {tower_id} 不存在或已归档")
        return tower

    # ------------------------------------------------- 1. 登记待撤站（交接函）
    def register_pending_dismantle(
        self,
        tower_id: int,
        original_equipment: str,
        handler: str,
        lost_reason: str = "",
    ) -> dict[str, Any]:
        """登记待撤站并开具撤站交接函。

        站点失联、暂时无法确认拆除时，先把原设备和待办经办人冻结在交接函里，
        通信站本身保持原状态、原地继续保障，绝不允许直接记成已拆除。
        """
        tower = self._tower(tower_id)
        if tower.get("status") == "已拆除":
            raise HandoverError("通信站已拆除，无需再登记待撤站")
        if self._open_letter(tower_id) is not None:
            raise HandoverError("该通信站已存在待处理的撤站交接函，不能重复登记")
        equipment = str(original_equipment or "").strip()
        person = str(handler or "").strip()
        if not equipment:
            raise HandoverError("撤站交接函必须记录原设备")
        if not person:
            raise HandoverError("撤站交接函必须记录待办经办人")

        self._letter_seq += 1
        letter_id = self._letter_seq
        letter: dict[str, Any] = {
            "id": letter_id,
            "tower_id": tower_id,
            "原站点位置": tower.get("站点位置", ""),
            "原设备": equipment,
            "原经办人": person,
            "实际处理人": None,
            "失联原因": str(lost_reason or "").strip(),
            "status": "待撤站",
            "pending": True,
            "contact_lost": bool(str(lost_reason or "").strip()),
            "verified": False,
            "takeover_done": False,
            "backup_tower_id": None,
            "relief_support_id": None,
            "recovered_equipment": [],
            "recovered_count": 0,
            "reissued_count": 0,
            "dismantled": False,
            "回收结果": "",
            "events": ["开具撤站交接函，冻结原设备与待办经办人"],
        }
        self._letters[letter_id] = letter

        tower["待撤站交接函"] = letter_id
        tower["pending"] = True
        if letter["contact_lost"]:
            tower["abnormal"] = True
            tower["失联原因"] = letter["失联原因"]
        return letter

    # ------------------------------------------------- 2. 失联与恢复
    def mark_contact_lost(self, tower_id: int, reason: str) -> dict[str, Any]:
        """通信保障登记站点失联，必须写明失联原因。"""
        reason = str(reason or "").strip()
        if not reason:
            raise HandoverError("通信保障必须说明失联原因")
        letter = self._open_letter(tower_id)
        if letter is None:
            raise HandoverError("站点未登记待撤站，不能标记失联")
        letter["contact_lost"] = True
        letter["失联原因"] = reason
        letter["events"].append(f"站点失联：{reason}，保留原站设备与经办人")
        tower = self._tower(tower_id)
        tower["abnormal"] = True
        tower["失联原因"] = reason
        return letter

    def restore_contact(self, tower_id: int) -> dict[str, Any]:
        """通信恢复后中断可继续处理，交接函与原设备/经办人保持不变。"""
        letter = self._open_letter(tower_id)
        if letter is None:
            raise HandoverError("站点没有进行中的撤站交接函")
        if not letter["contact_lost"]:
            raise HandoverError("站点当前未处于失联状态")
        letter["contact_lost"] = False
        letter["events"].append("通信恢复，撤站流程可继续处理")
        tower = self._tower(tower_id)
        tower["abnormal"] = False
        return letter

    # ------------------------------------------------- 3. 在途撤离确认回执
    def submit_evacuation_ack(
        self, tower_id: int, sender: str, payload: str | None = None
    ) -> tuple[dict[str, Any], bool]:
        """原班提交撤离确认。

        同一次在途确认重复提交只记一次（按交接函 + 实际发出人幂等）。
        回包允许为空，但空回包只是一张在途回执，永远不会把站点记成已拆除。
        返回 (回执, 是否为重复提交)。
        """
        sender = str(sender or "").strip()
        if not sender:
            raise HandoverError("撤离确认必须记录实际发出人")
        letter = self._open_letter(tower_id)
        if letter is None:
            raise HandoverError("站点未登记待撤站，不能提交撤离确认")

        for receipt in self._receipts.values():
            if (
                receipt["letter_id"] == letter["id"]
                and receipt["发出人"] == sender
                and receipt["状态"] in ("在途", "已送达", "迟到")
            ):
                # 同一次在途撤出确认重复提交：只记一次。
                return receipt, True

        self._receipt_seq += 1
        receipt_id = self._receipt_seq
        body = "" if payload is None else str(payload)
        receipt = {
            "id": receipt_id,
            "letter_id": letter["id"],
            "tower_id": tower_id,
            "发出人": sender,
            "回包": body,
            "empty": body.strip() == "",
            "状态": "在途",
            "可拆除": False,
        }
        self._receipts[receipt_id] = receipt
        letter["events"].append(f"收到 {sender} 的在途撤离确认（回包{'为空' if receipt['empty'] else '非空'}）")
        # 提交确认本身不改变站点状态：原站仍按交接函原地保障。
        return receipt, False

    def deliver_ack(self, receipt_id: int, late: bool = False) -> dict[str, Any]:
        """在途回执送达。

        - 迟到回执标记「迟到」但保留实际发出人；
        - 空回包送达后仍不可拆除，严禁据此把站点记成已拆除。
        """
        receipt = self._receipts.get(receipt_id)
        if receipt is None:
            raise HandoverError(f"撤离确认回执 {receipt_id} 不存在")
        receipt["状态"] = "迟到" if late else "已送达"
        # 只有带回包的回执才具备拆除参考价值；空回包始终不可拆除。
        receipt["可拆除"] = not receipt["empty"]
        letter = self.get_letter(receipt["letter_id"])
        letter["events"].append(
            f"回执 {receipt_id} {receipt['状态']}，发出人={receipt['发出人']}，"
            f"{'空回包不得记为已拆除' if receipt['empty'] else '回包非空可作拆除参考'}"
        )
        # 无论是否迟到、回包是否为空，送达动作都不直接改动通信站状态。
        return receipt

    # ------------------------------------------------- 4. 备用设备撑起覆盖
    def deploy_backup(
        self, tower_id: int, backup_equipment: str, quantity: int, crew: str
    ) -> dict[str, Any]:
        """领用备用设备新建备用通信站，临时撑起原站覆盖。"""
        if quantity <= 0:
            raise HandoverError("备用设备数量必须为正整数")
        letter = self._open_letter(tower_id)
        if letter is None:
            raise HandoverError("站点未登记待撤站，不能部署备用设备")
        original = self._tower(tower_id)
        rows = store.rows("comm_tower")
        backup_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        backup = {
            "id": backup_id,
            "status": "运行中",
            "pending": False,
            "abnormal": False,
            "disaster_event_id": original.get("disaster_event_id"),
            "站点位置": f"{original.get('站点位置', '')}（备用站）",
            "覆盖范围": original.get("覆盖范围", ""),
            "设备类型": f"{backup_equipment} x{quantity}",
            "信号强度": "临时保障",
            "架设时间": "临时架设",
            "维护人员": crew,
            "站点状态": "运行中",
            "备注说明": f"原站(id={tower_id})失联期间临时撑起覆盖",
            "备用_for": tower_id,
        }
        rows.append(backup)
        letter["backup_tower_id"] = backup_id
        letter["events"].append(f"备用设备 {backup_equipment}x{quantity} 撑起覆盖，备用站 id={backup_id}")
        return backup

    # ------------------------------------------------- 5. 替补班（技术支撑）到场
    def dispatch_relief(self, tower_id: int, relief_crew: str, equipment: str) -> dict[str, Any]:
        """派出替补支撑班，形成技术支撑记录，到场后先核对再决定能否接手。"""
        relief_crew = str(relief_crew or "").strip()
        if not relief_crew:
            raise HandoverError("替补班必须有班组名称")
        letter = self._open_letter(tower_id)
        if letter is None:
            raise HandoverError("站点未登记待撤站，不能派替补班")
        rows = store.rows("tech_support")
        support_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        support = {
            "id": support_id,
            "status": "待确认",
            "pending": True,
            "abnormal": False,
            "disaster_event_id": self._tower(tower_id).get("disaster_event_id"),
            "技术类型": "撤站接手支撑",
            "支撑事项": f"接手失联通信站 id={tower_id} 的撤站与设备处置",
            "投入设备": equipment,
            "操作人员": relief_crew,
            "支撑时段": "待确认",
            "产出结果": "待产出",
            "支撑状态": "待确认",
            "备注说明": "替补班到场，待核对撤站交接函",
            "接手_tower_id": tower_id,
        }
        rows.append(support)
        letter["relief_support_id"] = support_id
        letter["events"].append(f"替补班 {relief_crew} 到场，技术支撑记录 id={support_id}")
        return support

    def verify_handoff_letter(self, letter_id: int) -> dict[str, Any]:
        """技术支撑核对撤站交接函，是办理接手和执行撤出的共同前置。"""
        letter = self.get_letter(letter_id)
        if letter["verified"]:
            return letter
        letter["verified"] = True
        letter["events"].append("技术支撑已核对撤站交接函")
        return letter

    def handle_takeover(self, letter_id: int) -> dict[str, Any]:
        """替补班办理接手；未核对交接函一律不得接手。"""
        letter = self.get_letter(letter_id)
        if not letter["verified"]:
            raise HandoverError("技术支撑尚未核对撤站交接函，不能办理接手")
        if letter["relief_support_id"] is None:
            raise HandoverError("替补班尚未到场，无法办理接手")
        if letter["takeover_done"]:
            return letter
        letter["takeover_done"] = True
        letter["status"] = "已接手"
        support = store.find("tech_support", letter["relief_support_id"])
        if support is not None:
            support["status"] = "运行中"
            support["支撑状态"] = "运行中"
            support["pending"] = False
            support["备注说明"] = "已核对交接函并办理接手"
            letter["实际处理人"] = support.get("操作人员")
        letter["events"].append("替补班已办理接手，此后才可确认原站设备去向")
        return letter

    # ------------------------------------------------- 6. 设备回收与重新领用
    def confirm_recovery(self, letter_id: int, equipment: str, quantity: int, note: str = "") -> dict[str, Any]:
        """确认原站设备回收。只有办理接手之后才能确认原站设备去向。"""
        if quantity <= 0:
            raise HandoverError("回收设备数量必须为正整数")
        letter = self.get_letter(letter_id)
        if not letter["takeover_done"]:
            raise HandoverError("替补支撑办理接手后才可确认原站设备去向")
        record = {"设备": equipment, "数量": quantity, "备注": note}
        letter["recovered_equipment"].append(record)
        letter["recovered_count"] += quantity
        letter["events"].append(f"确认回收 {equipment}x{quantity}，进入可再次领用池")
        return record

    def reissuable_pool(self, letter_id: int) -> dict[str, Any]:
        """可再次领用设备只与已确认回收数量有关：余量 = 已回收 − 已领用。"""
        letter = self.get_letter(letter_id)
        return {
            "已确认回收": letter["recovered_count"],
            "已重新领用": letter["reissued_count"],
            "可领用余量": letter["recovered_count"] - letter["reissued_count"],
            "回收明细": list(letter["recovered_equipment"]),
        }

    def reissue_equipment(self, letter_id: int, quantity: int) -> dict[str, Any]:
        """从回收池中重新领用备用设备，数量不得超过已确认回收的余量。"""
        if quantity <= 0:
            raise HandoverError("领用数量必须为正整数")
        letter = self.get_letter(letter_id)
        pool = letter["recovered_count"] - letter["reissued_count"]
        if pool <= 0:
            raise HandoverError("没有已确认回收的设备可重新领用")
        if quantity > pool:
            raise HandoverError(
                f"领用数量 {quantity} 超过可再次领用余量 {pool}，备用设备重新领用只与已确认回收数量有关"
            )
        letter["reissued_count"] += quantity
        letter["events"].append(f"重新领用回收设备 x{quantity}，剩余可领用 {pool - quantity}")
        return self.reissuable_pool(letter_id)

    # ------------------------------------------------- 7. 凭实际回收结果结束原站
    def execute_dismantle(self, letter_id: int, recovery_result: str) -> dict[str, Any]:
        """技术支撑执行撤出、通信保障结束原站。

        硬性前置：交接函已核对、替补班已接手、通信已恢复、回收结果非空。
        回包/回收结果为空，或站点仍失联，都不能记成已拆除，原站设备与经办人保留。
        """
        result = str(recovery_result or "").strip()
        letter = self.get_letter(letter_id)
        if letter["dismantled"]:
            raise HandoverError("原站已凭回收结果结束，不能重复拆除")
        if not letter["verified"]:
            raise HandoverError("技术支撑尚未核对撤站交接函，不能执行撤出")
        if not letter["takeover_done"]:
            raise HandoverError("替补班尚未办理接手，不能执行撤出")
        if letter["contact_lost"]:
            raise HandoverError("站点失联无法确认拆除，保留原站设备与经办人，恢复后再处理")
        if not result:
            raise HandoverError("回包/回收结果为空，不能记成已拆除")

        tower = self._tower(letter["tower_id"])
        tower["status"] = "已拆除"
        tower["站点状态"] = "已拆除"
        tower["信号强度"] = "已拆除"
        tower["pending"] = False
        tower["abnormal"] = False
        tower["拆除回收结果"] = result
        tower["原设备经办人"] = letter["原经办人"]

        if letter["relief_support_id"] is not None:
            support = store.find("tech_support", letter["relief_support_id"])
            if support is not None:
                support["status"] = "已撤出"
                support["支撑状态"] = "已撤出"
                support["pending"] = False
                support["产出结果"] = result

        letter["dismantled"] = True
        letter["pending"] = False
        letter["status"] = "已拆除"
        letter["回收结果"] = result
        letter["events"].append(
            f"凭实际回收结果结束原站：{result}；原设备由 {letter['实际处理人']} 处置，"
            f"原经办人 {letter['原经办人']} 留痕"
        )
        return letter

    # ------------------------------------------------- 8. 场景核对快照
    def scenario_snapshot(self, tower_id: int) -> dict[str, Any]:
        """核对原站、替补站与可再次领用的设备各是什么。"""
        letter = self._open_letter(tower_id)
        if letter is None:
            # 已拆除的原站也要能核对：退而找最近一封关联交接函。
            closed = [
                item for item in self._letters.values()
                if item["tower_id"] == tower_id and item["dismantled"]
            ]
            if not closed:
                raise HandoverError("站点没有撤站交接函，无法生成核对快照")
            letter = closed[-1]

        original = self._tower(tower_id)
        backup = (
            store.find("comm_tower", letter["backup_tower_id"])
            if letter["backup_tower_id"] is not None else None
        )
        relief = (
            store.find("tech_support", letter["relief_support_id"])
            if letter["relief_support_id"] is not None else None
        )
        return {
            "原站": {
                "id": original.get("id"),
                "站点位置": original.get("站点位置"),
                "状态": original.get("status"),
                "原设备": letter["原设备"],
                "原经办人": letter["原经办人"],
                "实际处理人": letter["实际处理人"],
                "回收结果": letter["回收结果"],
            },
            "替补站": None if backup is None else {
                "id": backup.get("id"),
                "站点位置": backup.get("站点位置"),
                "状态": backup.get("status"),
                "设备类型": backup.get("设备类型"),
                "维护人员": backup.get("维护人员"),
            },
            "替补支撑": None if relief is None else {
                "id": relief.get("id"),
                "操作人员": relief.get("操作人员"),
                "状态": relief.get("status"),
            },
            "交接函": {
                "id": letter["id"],
                "状态": letter["status"],
                "已核对": letter["verified"],
                "已接手": letter["takeover_done"],
                "通信失联": letter["contact_lost"],
            },
            "可再次领用设备": self.reissuable_pool(letter["id"]),
            "撤离回执": [
                {
                    "id": r["id"], "发出人": r["发出人"], "状态": r["状态"],
                    "空回包": r["empty"], "可拆除": r["可拆除"],
                }
                for r in self.list_receipts(tower_id)
            ],
        }


station_handover_service = StationHandoverService()
