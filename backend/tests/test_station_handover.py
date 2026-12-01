"""失联站点撤站交接工作流测试。

覆盖业务约束：
- 失联先登记待撤站，交接函冻结原设备与经办人，站点原地保障、不得直接拆除；
- 失联原因必填，中断恢复后流程可继续；
- 在途撤离确认重复提交只记一次；空回包不能记成已拆除；迟到回执保留实际发出人；
- 备用设备新建备用站撑起覆盖；
- 技术支撑核对交接函后才能接手，接手后才能确认设备去向；
- 回收成功才可重新领用，领用数量只与已确认回收数量有关；
- 凭实际回收结果结束原站；快照能核对原站、替补站与可再次领用设备。
"""
from __future__ import annotations

import unittest

from app.main import app
from app.services.comm_tower import CommTowerService
from app.services.station_handover import (
    HandoverError,
    station_handover_service as handover,
)
from app.store import store


def make_running_tower(suffix: str = "") -> dict:
    """登记并架设一台运行中的通信站，作为撤站流程的原站。"""
    service = CommTowerService()
    entry, missing = service.create_entry({
        "站点位置": f"测试县救灾广场{suffix}",
        "覆盖范围": "县城3km半径",
        "设备类型": f"应急通信车基站{suffix}",
        "信号强度": "强",
        "维护人员": f"原设备班{suffix}",
    })
    assert not missing
    entry, _ = service.run_action(int(entry["id"]), "确认架设")
    return entry


class StationHandoverTestBase(unittest.TestCase):
    def setUp(self) -> None:
        handover.reset()

    def _open_letter(self, tower_id: int, reason: str = "山洪冲断光纤回传链路"):
        return handover.register_pending_dismantle(
            tower_id=tower_id,
            original_equipment="应急通信车4G/5G基站1套、卫星便携站1台",
            handler="原设备班-周班长",
            lost_reason=reason,
        )


class TestRegisterPendingDismantle(StationHandoverTestBase):
    def test_letter_freezes_equipment_and_handler_but_keeps_tower_running(self):
        tower = make_running_tower("A")
        letter = self._open_letter(int(tower["id"]))

        self.assertEqual(letter["原经办人"], "原设备班-周班长")
        self.assertIn("卫星便携站", letter["原设备"])
        self.assertEqual(letter["status"], "待撤站")
        # 登记待撤站绝不能把站点记成已拆除，原站原地继续保障。
        self.assertEqual(store.find("comm_tower", tower["id"])["status"], "运行中")
        self.assertEqual(store.find("comm_tower", tower["id"])["待撤站交接函"], letter["id"])
        self.assertTrue(letter["contact_lost"])

    def test_duplicate_registration_rejected(self):
        tower = make_running_tower("B")
        self._open_letter(int(tower["id"]))
        with self.assertRaises(HandoverError):
            self._open_letter(int(tower["id"]))

    def test_registration_requires_equipment_and_handler(self):
        tower = make_running_tower("C")
        with self.assertRaises(HandoverError):
            handover.register_pending_dismantle(int(tower["id"]), "", "周班长")
        with self.assertRaises(HandoverError):
            handover.register_pending_dismantle(int(tower["id"]), "基站1套", "")

    def test_cannot_register_for_dismantled_tower(self):
        tower = make_running_tower("D")
        CommTowerService().run_action(int(tower["id"]), "执行拆除")
        with self.assertRaises(HandoverError):
            self._open_letter(int(tower["id"]))


class TestContactLostAndRestore(StationHandoverTestBase):
    def test_lost_reason_is_mandatory(self):
        tower = make_running_tower("E")
        handover.register_pending_dismantle(
            int(tower["id"]), "基站1套", "周班长"  # 登记时未失联
        )
        with self.assertRaises(HandoverError):
            handover.mark_contact_lost(int(tower["id"]), "")
        letter = handover.mark_contact_lost(int(tower["id"]), "山体滑坡掩埋光缆")
        self.assertTrue(letter["contact_lost"])
        self.assertTrue(store.find("comm_tower", tower["id"])["abnormal"])

    def test_restore_allows_flow_to_continue_with_letter_kept(self):
        tower = make_running_tower("F")
        letter = self._open_letter(int(tower["id"]))
        self.assertTrue(letter["contact_lost"])

        restored = handover.restore_contact(int(tower["id"]))
        self.assertFalse(restored["contact_lost"])
        # 恢复后原设备与经办人仍在交接函里，流程继续处理。
        self.assertEqual(restored["原经办人"], "原设备班-周班长")
        self.assertFalse(store.find("comm_tower", tower["id"])["abnormal"])


class TestEvacuationAcknowledgements(StationHandoverTestBase):
    def test_empty_payload_never_dismantles_even_when_delivered_late(self):
        tower = make_running_tower("G")
        self._open_letter(int(tower["id"]))

        receipt, duplicated = handover.submit_evacuation_ack(
            int(tower["id"]), "原设备班-周班长", payload=None
        )
        self.assertFalse(duplicated)
        self.assertTrue(receipt["empty"])

        # 空回包迟到送达：保留实际发出人，但不可拆除、站点仍是运行中。
        delivered = handover.deliver_ack(int(receipt["id"]), late=True)
        self.assertEqual(delivered["状态"], "迟到")
        self.assertEqual(delivered["发出人"], "原设备班-周班长")
        self.assertFalse(delivered["可拆除"])
        self.assertEqual(store.find("comm_tower", tower["id"])["status"], "运行中")

    def test_duplicate_inflight_ack_recorded_only_once(self):
        tower = make_running_tower("H")
        self._open_letter(int(tower["id"]))

        first, dup1 = handover.submit_evacuation_ack(int(tower["id"]), "原设备班-周班长", "已撤")
        _, dup2 = handover.submit_evacuation_ack(int(tower["id"]), "原设备班-周班长", "已撤")
        self.assertFalse(dup1)
        self.assertTrue(dup2)  # 同一次在途撤出确认重复提交只记一次
        receipts = handover.list_receipts(int(tower["id"]))
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0]["id"], first["id"])

    def test_late_nonempty_ack_keeps_sender_and_becomes_reference(self):
        tower = make_running_tower("I")
        self._open_letter(int(tower["id"]))
        receipt, _ = handover.submit_evacuation_ack(int(tower["id"]), "原设备班-吴副班", "设备已清点")
        delivered = handover.deliver_ack(int(receipt["id"]), late=True)
        self.assertEqual(delivered["状态"], "迟到")
        self.assertEqual(delivered["发出人"], "原设备班-吴副班")
        self.assertTrue(delivered["可拆除"])
        # 回执送达本身也不直接拆除站点，拆除仍走交接流程的实际回收结果。
        self.assertEqual(store.find("comm_tower", tower["id"])["status"], "运行中")


class TestBackupAndReliefGuards(StationHandoverTestBase):
    def test_backup_tower_holds_coverage_and_links_to_original(self):
        tower = make_running_tower("J")
        letter = self._open_letter(int(tower["id"]))
        backup = handover.deploy_backup(int(tower["id"]), "便携微型基站", 2, "应急备件组")
        self.assertEqual(backup["status"], "运行中")
        self.assertEqual(backup["备用_for"], int(tower["id"]))
        self.assertEqual(handover.get_letter(int(letter["id"]))["backup_tower_id"], backup["id"])

    def test_takeover_requires_verified_letter(self):
        tower = make_running_tower("K")
        letter = self._open_letter(int(tower["id"]))
        handover.dispatch_relief(int(tower["id"]), "替补支撑班-郑班", "检测仪表1套")

        # 未核对交接函：既不能接手，也不能确认设备去向。
        with self.assertRaises(HandoverError):
            handover.handle_takeover(int(letter["id"]))
        with self.assertRaises(HandoverError):
            handover.confirm_recovery(int(letter["id"]), "基站", 1)

        handover.verify_handoff_letter(int(letter["id"]))
        taken = handover.handle_takeover(int(letter["id"]))
        self.assertTrue(taken["takeover_done"])
        support = store.find("tech_support", taken["relief_support_id"])
        self.assertEqual(support["status"], "运行中")
        self.assertEqual(taken["实际处理人"], "替补支撑班-郑班")

    def test_recovery_requires_takeover(self):
        tower = make_running_tower("L")
        letter = self._open_letter(int(tower["id"]))
        handover.verify_handoff_letter(int(letter["id"]))
        # 只核对、未接手，仍不能确认原站设备去向。
        with self.assertRaises(HandoverError):
            handover.confirm_recovery(int(letter["id"]), "基站", 1)


class TestRecoveryAndReissuePool(StationHandoverTestBase):
    def _ready_letter(self, suffix: str):
        tower = make_running_tower(suffix)
        letter = self._open_letter(int(tower["id"]))
        handover.dispatch_relief(int(tower["id"]), f"替补班{suffix}", "仪表1套")
        handover.verify_handoff_letter(int(letter["id"]))
        handover.handle_takeover(int(letter["id"]))
        return tower, letter

    def test_pool_tracks_only_confirmed_recovery(self):
        _, letter = self._ready_letter("M")
        handover.confirm_recovery(int(letter["id"]), "4G基站", 4)
        handover.confirm_recovery(int(letter["id"]), "卫星便携站", 1)

        pool = handover.reissuable_pool(int(letter["id"]))
        self.assertEqual(pool["已确认回收"], 5)
        self.assertEqual(pool["可领用余量"], 5)

        updated = handover.reissue_equipment(int(letter["id"]), 3)
        self.assertEqual(updated["可领用余量"], 2)
        self.assertEqual(updated["已重新领用"], 3)

    def test_reissue_cannot_exceed_recovered_quantity(self):
        _, letter = self._ready_letter("N")
        # 没有任何已确认回收：不能领用。
        with self.assertRaises(HandoverError):
            handover.reissue_equipment(int(letter["id"]), 1)

        handover.confirm_recovery(int(letter["id"]), "基站", 2)
        with self.assertRaises(HandoverError):
            handover.reissue_equipment(int(letter["id"]), 3)  # 超余量
        handover.reissue_equipment(int(letter["id"]), 2)
        with self.assertRaises(HandoverError):
            handover.reissue_equipment(int(letter["id"]), 1)  # 余量耗尽

    def test_invalid_quantities_rejected(self):
        _, letter = self._ready_letter("O")
        with self.assertRaises(HandoverError):
            handover.confirm_recovery(int(letter["id"]), "基站", 0)


class TestDismantleGuards(StationHandoverTestBase):
    def test_cannot_dismantle_while_contact_lost_or_result_empty(self):
        tower = make_running_tower("P")
        letter = self._open_letter(int(tower["id"]))
        handover.dispatch_relief(int(tower["id"]), "替补班P", "仪表1套")
        handover.verify_handoff_letter(int(letter["id"]))
        handover.handle_takeover(int(letter["id"]))

        # 站点失联无法确认拆除：保留原站设备与经办人。
        with self.assertRaises(HandoverError):
            handover.execute_dismantle(int(letter["id"]), "回收完成")
        self.assertEqual(store.find("comm_tower", tower["id"])["status"], "运行中")

        handover.restore_contact(int(tower["id"]))
        # 回包为空不能记成已拆除。
        with self.assertRaises(HandoverError):
            handover.execute_dismantle(int(letter["id"]), "")
        self.assertEqual(store.find("comm_tower", tower["id"])["status"], "运行中")

    def test_dismantle_with_real_recovery_closes_original_station(self):
        tower = make_running_tower("Q")
        letter = self._open_letter(int(tower["id"]))
        handover.dispatch_relief(int(tower["id"]), "替补班Q", "仪表1套")
        handover.verify_handoff_letter(int(letter["id"]))
        handover.handle_takeover(int(letter["id"]))
        handover.restore_contact(int(tower["id"]))
        handover.confirm_recovery(int(letter["id"]), "4G基站", 3)

        closed = handover.execute_dismantle(int(letter["id"]), "3台基站全部回收入库")
        self.assertTrue(closed["dismantled"])
        original = store.find("comm_tower", tower["id"])
        self.assertEqual(original["status"], "已拆除")
        self.assertEqual(original["拆除回收结果"], "3台基站全部回收入库")
        self.assertEqual(original["原设备经办人"], "原设备班-周班长")  # 原经办人留痕
        support = store.find("tech_support", closed["relief_support_id"])
        self.assertEqual(support["status"], "已撤出")
        # 重复拆除被拒绝。
        with self.assertRaises(HandoverError):
            handover.execute_dismantle(int(letter["id"]), "再拆一次")


class TestEndToEndScenario(StationHandoverTestBase):
    """完整叙事：先中断、再派替补并重试回执，两处分别办拆除与设备接手。"""

    def test_full_handover_saga_and_snapshot(self):
        # 1) 一台运行中的原站突发失联，登记待撤站（交接函冻结原设备/经办人）。
        tower = make_running_tower("终局")
        tower_id = int(tower["id"])
        letter = handover.register_pending_dismantle(
            tower_id,
            original_equipment="应急通信车4G/5G基站1套、卫星便携站1台",
            handler="原设备班-周班长",
            lost_reason="山洪冲断光纤回传链路",
        )
        letter_id = int(letter["id"])
        self.assertTrue(letter["contact_lost"])

        # 2) 原班提交撤离确认后没有收到结果：同一次确认重试只记一次，回执在途。
        ack, duplicated = handover.submit_evacuation_ack(tower_id, "原设备班-周班长", "人员已撤离")
        self.assertFalse(duplicated)
        _, duplicated_retry = handover.submit_evacuation_ack(tower_id, "原设备班-周班长", "人员已撤离")
        self.assertTrue(duplicated_retry)
        self.assertEqual(len(handover.list_receipts(tower_id)), 1)

        # 3) 备用设备临时撑起覆盖：新建备用通信站。
        backup = handover.deploy_backup(tower_id, "便携微型基站", 2, "应急备件组")

        # 4) 替补班到场想接手：先形成技术支撑记录，未核对前不能接手。
        relief = handover.dispatch_relief(tower_id, "替补支撑班-郑班", "检测仪表1套")
        with self.assertRaises(HandoverError):
            handover.handle_takeover(letter_id)

        # 5) 原班的离线确认此时迟到：保留实际发出人。
        late = handover.deliver_ack(int(ack["id"]), late=True)
        self.assertEqual(late["状态"], "迟到")
        self.assertEqual(late["发出人"], "原设备班-周班长")

        # 6) 通信恢复；技术支撑核对交接函 → 办理接手（设备接手在技术支撑处）。
        handover.restore_contact(tower_id)
        handover.verify_handoff_letter(letter_id)
        taken = handover.handle_takeover(letter_id)
        self.assertEqual(taken["实际处理人"], "替补支撑班-郑班")

        # 7) 接手后确认原站设备去向，回收成功的设备才可重新投入。
        handover.confirm_recovery(letter_id, "4G/5G基站", 3, note="外观完好")
        handover.confirm_recovery(letter_id, "卫星便携站", 1)
        pool = handover.reissue_equipment(letter_id, 2)
        self.assertEqual(pool["可领用余量"], 2)

        # 8) 拆除在通信保障处凭实际回收结果结束原站；空结果仍会被拒绝。
        with self.assertRaises(HandoverError):
            handover.execute_dismantle(letter_id, "")
        handover.execute_dismantle(letter_id, "4台设备全部回收入库")

        # 9) 核对原站、替补站与可再次领用的设备各是什么。
        snapshot = handover.scenario_snapshot(tower_id)
        self.assertEqual(snapshot["原站"]["状态"], "已拆除")
        self.assertEqual(snapshot["原站"]["原经办人"], "原设备班-周班长")
        self.assertEqual(snapshot["原站"]["实际处理人"], "替补支撑班-郑班")
        self.assertEqual(snapshot["原站"]["回收结果"], "4台设备全部回收入库")

        self.assertEqual(snapshot["替补站"]["id"], backup["id"])
        self.assertEqual(snapshot["替补站"]["状态"], "运行中")
        self.assertEqual(snapshot["替补站"]["维护人员"], "应急备件组")

        self.assertEqual(snapshot["替补支撑"]["id"], relief["id"])
        self.assertEqual(snapshot["替补支撑"]["状态"], "已撤出")

        self.assertEqual(snapshot["可再次领用设备"]["已确认回收"], 4)
        self.assertEqual(snapshot["可再次领用设备"]["已重新领用"], 2)
        self.assertEqual(snapshot["可再次领用设备"]["可领用余量"], 2)

        self.assertEqual(len(snapshot["撤离回执"]), 1)
        self.assertEqual(snapshot["撤离回执"][0]["发出人"], "原设备班-周班长")
        self.assertEqual(snapshot["撤离回执"][0]["状态"], "迟到")


class TestRouterRegistration(unittest.TestCase):
    def test_handover_routes_registered(self):
        paths = set()
        for route in app.routes:
            original = getattr(route, "original_router", None)
            candidates = original.routes if original is not None else [route]
            for sub in candidates:
                path = getattr(sub, "path", None)
                if path:
                    paths.add(path)
        self.assertIn("/api/station-handover/letters", paths)
        self.assertIn("/api/station-handover/towers/{tower_id}/snapshot", paths)


if __name__ == "__main__":
    unittest.main()
