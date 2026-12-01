<template>
  <section class="page handover-page">
    <header class="page-head">
      <div>
        <h2>失联站点撤站交接</h2>
        <p class="page-desc">
          通信保障与技术支撑协同：失联先登记待撤站、交接函冻结原设备与经办人；
          在途撤离确认重复只记一次、空回包不得记已拆除；核对交接函后替补班接手，
          回收成功的设备才能重新领用，最终凭实际回收结果结束原站。
        </p>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" data-testid="handover-error">{{ errorMessage }}</p>
    <p v-if="infoMessage" class="info-text" data-testid="handover-info">{{ infoMessage }}</p>

    <div class="handover-grid">
      <!-- 左：登记 + 交接函列表 -->
      <div class="panel">
        <h3>登记待撤站</h3>
        <form class="handover-form" @submit.prevent="submitRegister">
          <label class="create-field">
            <span>通信站 ID</span>
            <input v-model.number="registerForm.tower_id" data-testid="reg-tower" required type="number" />
          </label>
          <label class="create-field">
            <span>原设备（冻结到交接函）</span>
            <input v-model="registerForm.original_equipment" data-testid="reg-equipment" required />
          </label>
          <label class="create-field">
            <span>待办经办人</span>
            <input v-model="registerForm.handler" data-testid="reg-handler" required />
          </label>
          <label class="create-field">
            <span>失联原因（通信保障必须说明）</span>
            <input v-model="registerForm.lost_reason" data-testid="reg-reason" placeholder="如：山洪冲断光纤回传链路" />
          </label>
          <button class="btn primary" data-testid="reg-submit" type="submit" :disabled="busy">开具撤站交接函</button>
        </form>

        <h3 class="panel-sub">撤站交接函</h3>
        <table class="data-table">
          <thead>
            <tr><th>ID</th><th>原站</th><th>原经办人</th><th>状态</th><th>失联</th></tr>
          </thead>
          <tbody>
            <tr
              v-for="letter in letters"
              :key="letter.id"
              :class="{ selected: selectedId === letter.id }"
              :data-testid="`letter-row-${letter.id}`"
              @click="selectLetter(letter)"
            >
              <td>{{ letter.id }}</td>
              <td>{{ letter.原站点位置 }}（#{{ letter.tower_id }}）</td>
              <td>{{ letter.原经办人 }}</td>
              <td>{{ letter.status }}</td>
              <td>{{ letter.contact_lost ? '是' : '否' }}</td>
            </tr>
            <tr v-if="!letters.length">
              <td class="empty-state" colspan="5">暂无交接函，先为失联站点登记待撤站</td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- 右：选中交接函的流程操作与核对快照 -->
      <div class="panel" v-if="selected">
        <h3>交接函 #{{ selected.id }} 处置流程</h3>
        <dl class="letter-meta">
          <dt>原站</dt><dd>{{ selected.原站点位置 }}（ID {{ selected.tower_id }}）</dd>
          <dt>原设备</dt><dd>{{ selected.原设备 }}</dd>
          <dt>原经办人</dt><dd>{{ selected.原经办人 }}</dd>
          <dt>实际处理人</dt><dd>{{ selected.实际处理人 ?? '接手后确定' }}</dd>
          <dt>失联原因</dt><dd>{{ selected.失联原因 || '—' }}</dd>
          <dt>备用站</dt><dd>{{ selected.backup_tower_id ? `#${selected.backup_tower_id} 运行中` : '未部署' }}</dd>
          <dt>替补支撑</dt><dd>{{ selected.relief_support_id ? `#${selected.relief_support_id}` : '未到场' }}</dd>
        </dl>

        <ol class="step-list">
          <li>
            <strong>① 通信保障：失联 / 恢复</strong>
            <div class="step-actions">
              <button class="btn" :disabled="busy || !selected.contact_lost" @click="restore">通信恢复，继续处理</button>
              <span class="hint" v-if="!selected.contact_lost">当前通信正常</span>
            </div>
          </li>
          <li>
            <strong>② 原班在途撤离确认（重复提交只记一次）</strong>
            <div class="step-actions inline-form">
              <input v-model="ackSender" placeholder="实际发出人" data-testid="ack-sender" />
              <input v-model="ackPayload" placeholder="回包内容，留空表示空回包" data-testid="ack-payload" />
              <button class="btn" :disabled="busy" @click="submitAck">提交撤离确认</button>
            </div>
            <table class="data-table mini" v-if="acks.length">
              <thead><tr><th>ID</th><th>发出人</th><th>状态</th><th>空回包</th><th>送达</th></tr></thead>
              <tbody>
                <tr v-for="ack in acks" :key="ack.id">
                  <td>{{ ack.id }}</td><td>{{ ack.发出人 }}</td><td>{{ ack.状态 }}</td>
                  <td>{{ ack.empty ? '是' : '否' }}</td>
                  <td>
                    <button class="link" @click="deliver(ack.id, false)">送达</button>
                    <button class="link" @click="deliver(ack.id, true)">迟到送达</button>
                  </td>
                </tr>
              </tbody>
            </table>
          </li>
          <li>
            <strong>③ 备用设备临时撑起覆盖</strong>
            <div class="step-actions inline-form">
              <input v-model="backupForm.backup_equipment" placeholder="备用设备类型" data-testid="backup-equip" />
              <input v-model.number="backupForm.quantity" placeholder="数量" type="number" data-testid="backup-qty" />
              <input v-model="backupForm.crew" placeholder="保障班组" data-testid="backup-crew" />
              <button class="btn" :disabled="busy || selected.backup_tower_id !== null" @click="deployBackup">部署备用站</button>
            </div>
          </li>
          <li>
            <strong>④ 替补班到场（技术支撑）</strong>
            <div class="step-actions inline-form">
              <input v-model="reliefForm.relief_crew" placeholder="替补班组" data-testid="relief-crew" />
              <input v-model="reliefForm.equipment" placeholder="投入设备" data-testid="relief-equip" />
              <button class="btn" :disabled="busy || selected.relief_support_id !== null" @click="dispatchRelief">派出替补班</button>
            </div>
          </li>
          <li>
            <strong>⑤ 技术支撑核对交接函 → 办理接手</strong>
            <div class="step-actions">
              <button class="btn" :disabled="busy || selected.verified" @click="verify">核对撤站交接函</button>
              <button class="btn primary" :disabled="busy || selected.takeover_done" @click="takeover">办理接手</button>
              <span class="hint" v-if="!selected.verified">未核对前不能接手</span>
            </div>
          </li>
          <li>
            <strong>⑥ 确认原站设备回收（接手后才可办）</strong>
            <div class="step-actions inline-form">
              <input v-model="recoveryForm.equipment" placeholder="回收设备" data-testid="recover-equip" />
              <input v-model.number="recoveryForm.quantity" placeholder="数量" type="number" data-testid="recover-qty" />
              <button class="btn" :disabled="busy" @click="confirmRecovery">确认回收</button>
            </div>
          </li>
          <li>
            <strong>⑦ 回收设备重新领用（只与已确认回收数量有关）</strong>
            <div class="step-actions inline-form">
              <input v-model.number="reissueQty" placeholder="领用数量" type="number" data-testid="reissue-qty" />
              <button class="btn" :disabled="busy" @click="reissue">重新领用</button>
              <span class="hint">
                已回收 {{ pool.已确认回收 }} ｜ 已领用 {{ pool.已重新领用 }} ｜ 余量 {{ pool.可领用余量 }}
              </span>
            </div>
          </li>
          <li>
            <strong>⑧ 凭实际回收结果结束原站（空结果不得拆除）</strong>
            <div class="step-actions inline-form">
              <input v-model="recoveryResult" placeholder="实际回收结果" data-testid="dismantle-result" />
              <button class="btn primary" :disabled="busy || selected.dismantled" @click="dismantle">执行撤出并拆除原站</button>
            </div>
          </li>
        </ol>

        <h3 class="panel-sub">流程留痕</h3>
        <ul class="event-log">
          <li v-for="(event, index) in selected.events" :key="index">{{ event }}</li>
        </ul>

        <h3 class="panel-sub">核对快照（原站 / 替补站 / 可再次领用设备）</h3>
        <button class="btn" data-testid="snapshot-btn" :disabled="busy" @click="loadSnapshot">刷新核对快照</button>
        <table class="data-table mini" v-if="snapshot">
          <tbody>
            <tr><th>原站</th><td>{{ snapshot.原站.站点位置 }}（#{{ snapshot.原站.id }}）状态：{{ snapshot.原站.状态 }}</td></tr>
            <tr><th>原设备 / 经办人</th><td>{{ snapshot.原站.原设备 }} ｜ {{ snapshot.原站.原经办人 }}</td></tr>
            <tr><th>实际处理人</th><td>{{ snapshot.原站.实际处理人 ?? '—' }}</td></tr>
            <tr><th>替补站</th><td v-if="snapshot.替补站">#{{ snapshot.替补站.id }} {{ snapshot.替补站.设备类型 }}，{{ snapshot.替补站.状态 }}</td><td v-else>未部署</td></tr>
            <tr><th>替补支撑</th><td v-if="snapshot.替补支撑">#{{ snapshot.替补支撑.id }} {{ snapshot.替补支撑.操作人员 }}，{{ snapshot.替补支撑.状态 }}</td><td v-else>未到场</td></tr>
            <tr><th>可再次领用</th><td>已回收 {{ snapshot.可再次领用设备.已确认回收 }}，已领用 {{ snapshot.可再次领用设备.已重新领用 }}，余量 {{ snapshot.可再次领用设备.可领用余量 }}</td></tr>
            <tr><th>撤离回执</th><td>{{ snapshot.撤离回执.map((r) => `#${r.id} ${r.发出人}/${r.状态}${r.空回包 ? '(空回包)' : ''}`).join('；') || '无' }}</td></tr>
          </tbody>
        </table>
      </div>

      <div class="panel empty-tip" v-else>
        <p>在左侧选择一封撤站交接函，开始按步骤处置。</p>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  handoverApi,
  type AckReceipt,
  type HandoverLetter,
  type ReissuablePool,
  type ScenarioSnapshot,
} from '@/api/handover-service'

const letters = ref<HandoverLetter[]>([])
const selectedId = ref<number | null>(null)
const acks = ref<AckReceipt[]>([])
const snapshot = ref<ScenarioSnapshot | null>(null)
const pool = ref<ReissuablePool>({ 已确认回收: 0, 已重新领用: 0, 可领用余量: 0, 回收明细: [] })
const errorMessage = ref('')
const infoMessage = ref('')
const busy = ref(false)

const registerForm = ref({ tower_id: 0, original_equipment: '', handler: '', lost_reason: '' })
const ackSender = ref('原设备班-周班长')
const ackPayload = ref('')
const backupForm = ref({ backup_equipment: '便携微型基站', quantity: 1, crew: '应急备件组' })
const reliefForm = ref({ relief_crew: '替补支撑班', equipment: '检测仪表1套' })
const recoveryForm = ref({ equipment: '', quantity: 1 })
const reissueQty = ref(1)
const recoveryResult = ref('')

const selected = computed(() => letters.value.find((letter) => letter.id === selectedId.value) ?? null)

function flashInfo(message: string) {
  infoMessage.value = message
  errorMessage.value = ''
}

function flashError(message: string) {
  errorMessage.value = message
  infoMessage.value = ''
}

async function guard<T>(action: () => Promise<T>): Promise<T | undefined> {
  busy.value = true
  try {
    const result = await action()
    await reload()
    return result
  } catch (error) {
    flashError(error instanceof Error ? error.message : '操作失败')
    return undefined
  } finally {
    busy.value = false
  }
}

async function reload() {
  const payload = await handoverApi.listLetters()
  letters.value = payload.items
  if (selectedId.value !== null) {
    const fresh = letters.value.find((letter) => letter.id === selectedId.value)
    if (fresh) {
      const [ackPayloadData, poolData] = await Promise.all([
        handoverApi.listAcks(fresh.tower_id),
        handoverApi.reissuablePool(fresh.id),
      ])
      acks.value = ackPayloadData.items
      pool.value = poolData
    }
  }
}

async function submitRegister() {
  const created = await guard(() => handoverApi.registerLetter({ ...registerForm.value }))
  if (created) {
    selectedId.value = created.id
    flashInfo(`已开具撤站交接函 #${created.id}，原设备与经办人已冻结，原站原地继续保障`)
    registerForm.value = { tower_id: 0, original_equipment: '', handler: '', lost_reason: '' }
  }
}

function selectLetter(letter: HandoverLetter) {
  selectedId.value = letter.id
  snapshot.value = null
  errorMessage.value = ''
}

async function restore() {
  if (!selected.value) return
  await guard(() => handoverApi.restoreContact(selected.value!.tower_id))
}

async function submitAck() {
  if (!selected.value) return
  const result = await guard(() =>
    handoverApi.submitAck(selected.value!.tower_id, ackSender.value, ackPayload.value.trim() || null),
  )
  if (result) {
    flashInfo(result.duplicated ? '同一次在途确认重复提交，只记一次' : `撤离确认回执 #${result.receipt.id} 已登记（在途）`)
    ackPayload.value = ''
  }
}

async function deliver(ackId: number, late: boolean) {
  const receipt = await guard(() => handoverApi.deliverAck(ackId, late))
  if (receipt) {
    flashInfo(
      receipt.empty
        ? `回执 #${ackId} 已${late ? '迟到' : ''}送达：空回包不得记成已拆除，发出人 ${receipt.发出人} 保留`
        : `回执 #${ackId} 已${late ? '迟到' : ''}送达，发出人 ${receipt.发出人}`,
    )
  }
}

async function deployBackup() {
  if (!selected.value) return
  await guard(() =>
    handoverApi.deployBackup({ tower_id: selected.value!.tower_id, ...backupForm.value }),
  )
}

async function dispatchRelief() {
  if (!selected.value) return
  await guard(() =>
    handoverApi.dispatchRelief({ tower_id: selected.value!.tower_id, ...reliefForm.value }),
  )
}

async function verify() {
  if (!selected.value) return
  await guard(() => handoverApi.verifyLetter(selected.value!.id))
}

async function takeover() {
  if (!selected.value) return
  await guard(() => handoverApi.takeover(selected.value!.id))
}

async function confirmRecovery() {
  if (!selected.value) return
  await guard(() =>
    handoverApi.confirmRecovery(selected.value!.id, { ...recoveryForm.value }),
  )
}

async function reissue() {
  if (!selected.value) return
  await guard(() => handoverApi.reissue(selected.value!.id, reissueQty.value))
}

async function dismantle() {
  if (!selected.value) return
  await guard(() => handoverApi.dismantle(selected.value!.id, recoveryResult.value))
}

async function loadSnapshot() {
  if (!selected.value) return
  try {
    snapshot.value = await handoverApi.snapshot(selected.value.tower_id)
  } catch (error) {
    flashError(error instanceof Error ? error.message : '快照读取失败')
  }
}

onMounted(reload)
</script>

<style scoped>
.handover-grid {
  display: grid;
  grid-template-columns: minmax(360px, 1fr) minmax(420px, 1.4fr);
  gap: 16px;
}
.panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
}
.panel h3 { margin: 0 0 10px; font-size: 15px; }
.panel-sub { margin-top: 18px !important; }
.handover-form { display: flex; flex-direction: column; gap: 8px; }
.data-table tr.selected { background: #eff6ff; cursor: pointer; }
.data-table tbody tr:not(.selected) { cursor: pointer; }
.data-table.mini { margin-top: 8px; }
.letter-meta {
  display: grid;
  grid-template-columns: 96px 1fr;
  gap: 6px 10px;
  margin: 0 0 12px;
  font-size: 13px;
}
.letter-meta dt { color: var(--muted); }
.letter-meta dd { margin: 0; }
.step-list { padding-left: 18px; display: flex; flex-direction: column; gap: 12px; }
.step-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 6px; }
.step-actions.inline-form input {
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 6px 8px;
  min-width: 120px;
}
.hint { color: var(--muted); font-size: 12px; }
.event-log { margin: 6px 0 0; padding-left: 18px; font-size: 12px; color: #475569; }
.event-log li { margin-bottom: 4px; }
.info-text { color: #175cd3; }
.empty-tip { display: grid; place-items: center; color: var(--muted); }
@media (max-width: 980px) {
  .handover-grid { grid-template-columns: 1fr; }
}
</style>
