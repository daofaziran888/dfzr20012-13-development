<template>
  <section class="page" data-testid="diff-view">
    <header class="page-head">
      <div>
        <h2>条文差异处置视图</h2>
        <p class="page-desc">
          基于两份确定的合同原文逐条核对：条号移动不新增处置项但可回溯旧证据，
          正文变化进入语义复核清单，未解决差异可关联旧版外聘意见送审。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="open-generic-compare" @click="goGenericCompare">
          返回字段比对
        </button>
      </div>
    </header>

    <form class="analysis-form" @submit.prevent="generate">
      <label>
        基准合同（旧版原文）
        <select v-model.number="baseId" data-testid="select-base">
          <option v-for="c in contracts" :key="c.id" :value="Number(c.id)">
            #{{ c.id }} {{ c['合同名称'] }}（{{ c['生效版本'] }}）
          </option>
        </select>
      </label>
      <label>
        对比合同（新版原文）
        <select v-model.number="compareId" data-testid="select-compare">
          <option v-for="c in contracts" :key="c.id" :value="Number(c.id)">
            #{{ c.id }} {{ c['合同名称'] }}（{{ c['生效版本'] }}）
          </option>
        </select>
      </label>
      <button class="btn primary" data-testid="generate-diff" type="submit" :disabled="loading">
        {{ loading ? '生成中…' : '生成/刷新差异视图' }}
      </button>
    </form>

    <p v-if="errorMessage" class="error-text" data-testid="diff-error">{{ errorMessage }}</p>

    <template v-if="view">
      <div class="stat-row">
        <article class="stat-card">
          <span class="stat-label">条文移动（不处置）</span>
          <strong class="stat-value">{{ view.stats.moved ?? 0 }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">可办理差异</span>
          <strong class="stat-value">{{ view.stats.actionable ?? 0 }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">无变化条文</span>
          <strong class="stat-value">{{ view.stats.unchanged ?? 0 }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">待确认外聘意见</span>
          <strong class="stat-value">{{ pendingOpinionCount }}</strong>
        </article>
      </div>

      <div class="diff-contract-refs">
        <div>
          <strong>旧版原文：</strong>{{ view.base_contract.name }}
          （{{ view.base_contract.code }} / {{ view.base_contract.version }}）
        </div>
        <div>
          <strong>新版原文：</strong>{{ view.compare_contract.name }}
          （{{ view.compare_contract.code }} / {{ view.compare_contract.version }}）
        </div>
      </div>

      <h3>条文匹配与差异处置</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>匹配关系</th>
              <th>旧版条文（原文）</th>
              <th>新版条文（原文）</th>
              <th>风险变化 / 移动说明</th>
              <th>旧证据定位</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="pair in view.pairs"
              :key="pairKey(pair)"
              :data-testid="`pair-${pairKey(pair)}`"
              :class="`kind-${pair.kind}`"
            >
              <td>
                <span class="kind-tag" :data-kind="pair.kind">{{ pair.kind_label }}</span>
              </td>
              <td class="clause-cell">
                <template v-if="pair.old_text">{{ pair.old_text }}</template>
                <span v-else class="muted">旧版无对应条文</span>
              </td>
              <td class="clause-cell">
                <template v-if="pair.new_text">{{ pair.new_text }}</template>
                <span v-else class="muted">新版已删除</span>
              </td>
              <td>
                <div v-if="pair.kind === 'moved'" class="move-note">{{ pair.move_note }}</div>
                <template v-else-if="pair.semantics">
                  <div v-for="tag in pair.semantics.semantic_tags" :key="tag" class="risk-tag">
                    {{ tag }}
                  </div>
                  <div class="muted">风险变化：{{ pair.semantics.risk_change }}</div>
                </template>
                <span v-else class="muted">—</span>
              </td>
              <td>
                <button
                  v-if="pair.new_number !== null"
                  class="link"
                  type="button"
                  :data-testid="`evidence-${pair.new_number}`"
                  @click="showEvidence(pair.new_number as number)"
                >
                  新第{{ pair.new_number }}条 → 旧证据
                </button>
                <span v-else class="muted">—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <h3>语义复核清单（仅正文变化项）</h3>
      <p class="page-desc">
        纯条号移动不生成处置项；下列每项差异依据两份原文核对，可单独送审，已通过项不会重复送审。
      </p>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>差异标识</th>
              <th>类型</th>
              <th>复核要点</th>
              <th>处置状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="d in view.dispositions" :key="d.key" :data-testid="`disposition-${d.key}`">
              <td>{{ d.key }}</td>
              <td>{{ d.kind_label }}</td>
              <td>
                <ul class="check-list">
                  <li v-for="item in d.review_checklist" :key="item.point">
                    <input type="checkbox" :checked="item.checked" readonly @click.prevent />
                    {{ item.point }}
                  </li>
                </ul>
              </td>
              <td>
                <span class="status-tag" data-status-tag :data-status="d.resolution_status">
                  {{ d.resolution_status }}
                </span>
                <div v-if="appraisalResultText(d)" class="muted">{{ appraisalResultText(d) }}</div>
              </td>
              <td class="row-actions">
                <button
                  class="btn primary"
                  type="button"
                  :data-testid="`submit-${d.key}`"
                  :disabled="!canSubmit(d)"
                  @click="openReview(d)"
                >
                  {{ d.approval_result === '不予受理' ? '补证后再次送审' : '提交复核送审' }}
                </button>
              </td>
            </tr>
            <tr v-if="!view.dispositions.length">
              <td colspan="5" class="empty-state">没有需要处置的差异（条文仅移动或未变化）</td>
            </tr>
          </tbody>
        </table>
      </div>

      <h3>关联外聘意见（仅适用于旧版原文）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>意见书</th>
              <th>律所</th>
              <th>引用旧条文</th>
              <th>实际适用范围</th>
              <th>确认状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="o in view.external_opinions" :key="o.id" :data-testid="`opinion-${o.id}`">
              <td>{{ o.code }}</td>
              <td>{{ o.law_firm }}</td>
              <td>
                {{ o.cited_clauses }}
                <div class="muted">关联旧条号：{{ o.related_old_numbers.join('、') || '—' }}</div>
              </td>
              <td>
                {{ o.applicable_scope }}
                <div class="opinion-warning">{{ o.scope_warning }}</div>
              </td>
              <td>
                <span class="status-tag" :data-status="o.status">{{ o.status }}</span>
                <span v-if="o.conflict_flag" class="risk-tag">适用依据冲突</span>
              </td>
              <td>
                <button
                  v-if="o.pending_confirmation"
                  class="btn"
                  type="button"
                  :data-testid="`confirm-opinion-${o.id}`"
                  @click="confirmOpinion(o.id)"
                >
                  确认意见
                </button>
                <span v-else class="muted">已确认（仍限旧版原文）</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <div v-if="evidence" class="modal-backdrop" data-testid="evidence-modal" @click.self="evidence = null">
      <div class="modal">
        <h3>旧证据定位</h3>
        <p><strong>新版条号：</strong>第{{ evidence.new_number }}条 {{ evidence.new_title }}</p>
        <p><strong>旧版条号：</strong>第{{ evidence.old_number }}条 {{ evidence.old_title }}</p>
        <p><strong>匹配结论：</strong>{{ evidence.kind_label }}（正文是否未改：{{ evidence.body_unchanged ? '是' : '否' }}）</p>
        <blockquote class="evidence-text">{{ evidence.old_text }}</blockquote>
        <p class="muted">{{ evidence.evidence_note }}</p>
        <div class="page-actions">
          <button class="btn primary" type="button" @click="evidence = null">关闭</button>
        </div>
      </div>
    </div>

    <div v-if="reviewTarget" class="modal-backdrop" data-testid="review-modal" @click.self="closeReview">
      <form class="modal" @submit.prevent="submitReview">
        <h3>差异送审：{{ reviewTarget.key }}</h3>
        <p class="muted">
          {{ reviewTarget.kind_label }}｜旧 {{ reviewTarget.old_title ?? '（无）' }}
          → 新 {{ reviewTarget.new_title ?? '（删除）' }}
        </p>
        <label class="create-field">
          <span>关联外聘意见（可选，仅作为旧版原文证据）</span>
          <select v-model="selectedOpinionId" data-testid="review-opinion-select">
            <option :value="null">不关联外聘意见</option>
            <option v-for="o in view?.external_opinions ?? []" :key="o.id" :value="o.id">
              {{ o.code }}｜{{ o.law_firm }}｜{{ o.status }}
            </option>
          </select>
        </label>
        <p v-if="selectedOpinion" class="opinion-warning">{{ selectedOpinion.scope_warning }}</p>
        <label class="create-field">
          <span>补证 / 说明</span>
          <input v-model="reviewRemark" data-testid="review-remark" placeholder="补证后再次送审时填写补充材料说明" />
        </label>
        <p v-if="reviewError" class="error-text">{{ reviewError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="closeReview">取消</button>
          <button class="btn primary" data-testid="confirm-review" type="submit" :disabled="submitting">
            {{ submitting ? '提交中…' : '确认提交复核' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>差异按两份确定的合同原文核对，外聘意见不冒充新版条文</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { listEntries } from '@/api/backend-service'
import {
  buildDiffView,
  confirmExternalOpinion,
  loadDiffView,
  submitDispositionReview,
  traceEvidence,
} from '@/api/diff-service'
import type { DiffView, Disposition, ExternalOpinionView } from '@/api/diff-service'
import type { EntryRow } from '@/data/types'

const router = useRouter()
const contracts = ref<EntryRow[]>([])
const baseId = ref(1)
const compareId = ref(4)
const view = ref<DiffView | null>(null)
const loading = ref(false)
const errorMessage = ref('')
const evidence = ref<Record<string, unknown> | null>(null)

const reviewTarget = ref<Disposition | null>(null)
const selectedOpinionId = ref<number | null>(null)
const reviewRemark = ref('')
const reviewError = ref('')
const submitting = ref(false)

const pendingOpinionCount = computed(
  () => (view.value?.external_opinions ?? []).filter((o) => o.pending_confirmation).length,
)
const selectedOpinion = computed<ExternalOpinionView | null>(() => {
  if (selectedOpinionId.value === null || !view.value) return null
  return view.value.external_opinions.find((o) => o.id === selectedOpinionId.value) ?? null
})

function pairKey(pair: { old_number: number | null; new_number: number | null }): string {
  return `old-${pair.old_number ?? 'x'}/new-${pair.new_number ?? 'x'}`
}

function canSubmit(disposition: Disposition): boolean {
  if (disposition.approval_result === '通过') return false
  if (disposition.resolution_status === '送审中') return false
  return true
}

function appraisalResultText(d: Disposition): string {
  if (d.last_approval_code) {
    return `最近审批：${d.last_approval_code}｜${d.approval_result ?? '在途'}（第${d.approval_round}次）`
  }
  return ''
}

async function generate() {
  loading.value = true
  errorMessage.value = ''
  try {
    view.value = await buildDiffView(baseId.value, compareId.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '差异视图生成失败'
  } finally {
    loading.value = false
  }
}

async function showEvidence(newNumber: number) {
  if (!view.value) return
  evidence.value = await traceEvidence(view.value.compare_id, newNumber)
}

function openReview(disposition: Disposition) {
  reviewTarget.value = disposition
  selectedOpinionId.value = null
  reviewRemark.value = ''
  reviewError.value = ''
}

function closeReview() {
  reviewTarget.value = null
  reviewError.value = ''
}

async function submitReview() {
  if (!view.value || !reviewTarget.value) return
  submitting.value = true
  reviewError.value = ''
  try {
    const result = await submitDispositionReview(
      view.value.compare_id,
      reviewTarget.value.key,
      selectedOpinionId.value,
      reviewRemark.value,
    )
    if (!result.ok) throw new Error(result.message)
    closeReview()
    view.value = await loadDiffView(view.value.compare_id)
  } catch (error) {
    reviewError.value = error instanceof Error ? error.message : '送审失败'
  } finally {
    submitting.value = false
  }
}

async function confirmOpinion(opinionId: number) {
  errorMessage.value = ''
  try {
    const result = await confirmExternalOpinion(opinionId)
    if (!result.ok) throw new Error(result.message)
    if (view.value) {
      // 重新生成视图：处置/审批状态会保留，同时刷新外聘意见快照
      view.value = await buildDiffView(
        view.value.base_contract.id,
        view.value.compare_contract.id,
      )
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '意见确认失败'
  }
}

function goGenericCompare() {
  void router.push('/compare')
}

onMounted(async () => {
  const page = await listEntries('contract')
  contracts.value = page.items
  if (contracts.value.length >= 2 && !contracts.value.some((c) => Number(c.id) === baseId.value)) {
    baseId.value = Number(contracts.value[0].id)
  }
  await generate()
})
</script>

<style scoped>
.diff-contract-refs {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 12px;
  font-size: 13px;
}
.clause-cell {
  min-width: 260px;
  max-width: 420px;
  white-space: pre-wrap;
  line-height: 1.6;
}
.kind-tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 10px;
  font-size: 12px;
  background: #e2e8f0;
}
.kind-tag[data-kind='changed'] { background: #fee4e2; color: #b42318; }
.kind-tag[data-kind='moved'] { background: #fef3c7; color: #92400e; }
.kind-tag[data-kind='added'] { background: #dcfce7; color: #166534; }
.kind-tag[data-kind='removed'] { background: #fee2e2; color: #991b1b; }
.risk-tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 10px;
  font-size: 12px;
  background: #dbeafe;
  color: #1d4ed8;
  margin: 2px 4px 2px 0;
}
.move-note { color: #92400e; font-size: 13px; }
.muted { color: var(--muted); font-size: 12px; }
.opinion-warning {
  margin-top: 4px;
  color: #b42318;
  font-size: 12px;
}
.status-tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 10px;
  font-size: 12px;
  background: #e2e8f0;
}
.status-tag[data-status='可办理'] { background: #dcfce7; color: #166534; }
.status-tag[data-status='送审中'] { background: #fef3c7; color: #92400e; }
.status-tag[data-status='未解决'] { background: #fee4e2; color: #b42318; }
.check-list { margin: 0; padding-left: 18px; font-size: 13px; }
.check-list li { margin-bottom: 4px; }
.evidence-text {
  border-left: 3px solid var(--brand);
  background: #f8fafc;
  padding: 8px 12px;
  white-space: pre-wrap;
  font-size: 13px;
}
tr.kind-moved { background: #fffdf5; }
tr.kind-changed { background: #fff7f6; }
</style>
