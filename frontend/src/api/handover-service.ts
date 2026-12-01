/**
 * 失联站点撤站交接工作流接口。
 *
 * 对应后端 /api/station-handover：登记待撤站、在途撤离回执、备用站、
 * 替补接手、设备回收与重新领用、凭实际回收结果拆除原站。
 */
import { request } from './client'

export type HandoverLetter = {
  id: number
  tower_id: number
  原站点位置: string
  原设备: string
  原经办人: string
  实际处理人: string | null
  失联原因: string
  status: string
  pending: boolean
  contact_lost: boolean
  verified: boolean
  takeover_done: boolean
  backup_tower_id: number | null
  relief_support_id: number | null
  recovered_equipment: Array<{ 设备: string; 数量: number; 备注: string }>
  recovered_count: number
  reissued_count: number
  dismantled: boolean
  回收结果: string
  events: string[]
}

export type AckReceipt = {
  id: number
  letter_id: number
  tower_id: number
  发出人: string
  回包: string
  empty: boolean
  状态: string
  可拆除: boolean
}

export type ReissuablePool = {
  已确认回收: number
  已重新领用: number
  可领用余量: number
  回收明细: Array<{ 设备: string; 数量: number; 备注: string }>
}

export type ScenarioSnapshot = {
  原站: {
    id: number
    站点位置: string
    状态: string
    原设备: string
    原经办人: string
    实际处理人: string | null
    回收结果: string
  }
  替补站: { id: number; 站点位置: string; 状态: string; 设备类型: string; 维护人员: string } | null
  替补支撑: { id: number; 操作人员: string; 状态: string } | null
  交接函: { id: number; 状态: string; 已核对: boolean; 已接手: boolean; 通信失联: boolean }
  可再次领用设备: ReissuablePool
  撤离回执: Array<{ id: number; 发出人: string; 状态: string; 空回包: boolean; 可拆除: boolean }>
}

async function postJson<T>(path: string, body: Record<string, unknown> = {}): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  const data = (await response.json()) as T & { ok?: boolean; message?: string }
  if (!response.ok) {
    throw new Error(data.message ?? `接口返回 ${response.status}`)
  }
  return data
}

async function getJson<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as T
}

export const handoverApi = {
  listLetters: () => getJson<{ items: HandoverLetter[]; total: number }>('/api/station-handover/letters'),
  registerLetter: (body: {
    tower_id: number
    original_equipment: string
    handler: string
    lost_reason?: string
  }) => postJson<HandoverLetter>('/api/station-handover/letters', body),
  markLost: (towerId: number, reason: string) =>
    postJson<HandoverLetter>(`/api/station-handover/towers/${towerId}/contact-lost`, { reason }),
  restoreContact: (towerId: number) =>
    postJson<HandoverLetter>(`/api/station-handover/towers/${towerId}/contact-restored`),
  submitAck: (towerId: number, sender: string, payload: string | null) =>
    postJson<{ receipt: AckReceipt; duplicated: boolean }>('/api/station-handover/acknowledgements', {
      tower_id: towerId,
      sender,
      payload,
    }),
  listAcks: (towerId?: number) =>
    getJson<{ items: AckReceipt[]; total: number }>(
      `/api/station-handover/acknowledgements${towerId ? `?tower_id=${towerId}` : ''}`,
    ),
  deliverAck: (receiptId: number, late: boolean) =>
    postJson<AckReceipt>(`/api/station-handover/acknowledgements/${receiptId}/delivery`, { late }),
  deployBackup: (body: { tower_id: number; backup_equipment: string; quantity: number; crew: string }) =>
    postJson<Record<string, unknown>>('/api/station-handover/backup-towers', body),
  dispatchRelief: (body: { tower_id: number; relief_crew: string; equipment: string }) =>
    postJson<Record<string, unknown>>('/api/station-handover/relief-supports', body),
  verifyLetter: (letterId: number) =>
    postJson<HandoverLetter>(`/api/station-handover/letters/${letterId}/verification`),
  takeover: (letterId: number) =>
    postJson<HandoverLetter>(`/api/station-handover/letters/${letterId}/takeover`),
  confirmRecovery: (letterId: number, body: { equipment: string; quantity: number; note?: string }) =>
    postJson<{ 设备: string; 数量: number; 备注: string }>(
      `/api/station-handover/letters/${letterId}/recoveries`,
      body,
    ),
  reissuablePool: (letterId: number) =>
    getJson<ReissuablePool>(`/api/station-handover/letters/${letterId}/reissuable-pool`),
  reissue: (letterId: number, quantity: number) =>
    postJson<ReissuablePool>(`/api/station-handover/letters/${letterId}/reissues`, { quantity }),
  dismantle: (letterId: number, recoveryResult: string) =>
    postJson<HandoverLetter>(`/api/station-handover/letters/${letterId}/dismantle`, {
      recovery_result: recoveryResult,
    }),
  snapshot: (towerId: number) =>
    getJson<ScenarioSnapshot>(`/api/station-handover/towers/${towerId}/snapshot`),
}
