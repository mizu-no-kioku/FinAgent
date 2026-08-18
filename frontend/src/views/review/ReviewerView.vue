<template>
  <div class="review-view">
    <el-card>
      <template #header>
        <span>待确认核验列表</span>
        <el-button style="float: right" :icon="Refresh" circle size="small" @click="fetchList" />
      </template>

      <el-table :data="list" v-loading="loading" size="default">
        <el-table-column prop="analyst_name" label="提交人" width="120" />
        <el-table-column prop="project_title" label="核验项目" />
        <el-table-column prop="submitted_at" label="提交时间" width="180" />
        <el-table-column label="AI 预核验分" width="120">
          <template #default="{ row }">
            {{ row.pre_review?.total_score }} / {{ row.pre_review?.full_score }}
          </template>
        </el-table-column>
        <el-table-column label="待确认项数" width="100">
          <template #default="{ row }">
            <el-tag type="warning" size="small">{{ row.pre_review?.needs_review_count }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button type="primary" text size="small" @click="openReview(row.job_id)">
              审阅
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-drawer v-model="drawerVisible" title="核验确认" size="65%" direction="rtl" destroy-on-close>
      <div v-if="currentReview" class="review-drawer">
        <el-descriptions :column="3" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="AI 预核验分">
            <b>{{ currentReview.pre_review_summary?.total_score }}</b>
            / {{ currentReview.pre_review_summary?.full_score }} 分
          </el-descriptions-item>
          <el-descriptions-item label="待确认项数">
            <el-tag type="warning" size="small">
              {{ currentReview.pre_review_summary?.by_item?.filter(q => q.needs_review).length }} 项
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="风险点">
            <span v-if="!currentReview.risk_points?.length" style="color:#999">—</span>
            <el-tag
              v-for="rp in currentReview.risk_points?.slice(0, 3)"
              :key="rp.tag"
              type="danger"
              size="small"
              style="margin-right: 4px"
            >
              {{ rp.tag }}
            </el-tag>
          </el-descriptions-item>
        </el-descriptions>

        <el-collapse v-model="expandedKeys">
          <el-collapse-item
            v-for="q in currentReview.pre_review_summary?.by_item"
            :key="q.item_id"
            :name="q.item_id"
          >
            <template #title>
              <div class="q-title-row">
                <span class="q-no">第 {{ q.item_no }} 项</span>
                <el-tag :type="typeTagType(q.item_type)" size="small" style="margin-left: 6px">
                  {{ typeLabel(q.item_type) }}
                </el-tag>
                <el-tag
                  :type="scoreChanged(q) ? 'danger' : (q.needs_review ? 'warning' : 'success')"
                  size="small"
                  style="margin-left: 6px"
                >
                  {{ scoreChanged(q) ? '已改分 ' + modifications[q.item_id]?.new_score : q.score }}
                  / {{ q.full_score }} 分
                  <span v-if="q.needs_review && !scoreChanged(q)">· 需确认</span>
                </el-tag>
              </div>
            </template>

            <div class="q-detail">
              <div v-if="q.content" class="q-section">
                <div class="q-label">检查项</div>
                <div class="q-content">{{ q.content }}</div>
              </div>

              <div class="q-row">
                <div class="q-col">
                  <div class="q-label">提取数据</div>
                  <div class="q-answer">{{ q.extracted_value || '（未提取到数据）' }}</div>
                </div>
                <div v-if="q.expected_value" class="q-col">
                  <div class="q-label">期望口径</div>
                  <div class="q-answer correct">{{ q.expected_value }}</div>
                </div>
              </div>

              <div class="q-section">
                <div class="q-label">AI 核验反馈</div>
                <div class="q-feedback">{{ q.ai_feedback }}</div>
              </div>

              <div v-if="q.rule_results?.length" class="q-section">
                <div class="q-label">规则明细</div>
                <div v-for="(pt, i) in q.rule_results" :key="i" class="point-row">
                  <el-icon :color="pt.passed ? '#67c23a' : '#f56c6c'">
                    <component :is="pt.passed ? 'CircleCheck' : 'CircleClose'" />
                  </el-icon>
                  <span style="margin-left: 4px">{{ pt.rule_desc }}（{{ pt.rule_score }}分）</span>
                  <span v-if="!pt.passed && pt.missing" style="color:#f56c6c; margin-left: 4px">— {{ pt.missing }}</span>
                </div>
              </div>

              <div class="q-modify-row">
                <span class="q-label" style="min-width: 64px">复核人改分</span>
                <el-input-number
                  v-model="modifications[q.item_id].new_score"
                  :min="0"
                  :max="q.full_score"
                  size="small"
                  style="width: 110px"
                  @change="onScoreChange(q)"
                />
                <span style="font-size:12px; color:#909399; margin: 0 4px">/ {{ q.full_score }}</span>
                <el-input
                  v-model="modifications[q.item_id].comment"
                  placeholder="复核人批注（可选）"
                  size="small"
                  style="flex: 1; min-width: 180px; max-width: 320px"
                />
              </div>
            </div>
          </el-collapse-item>
        </el-collapse>

        <div class="action-bar">
          <div style="font-size:13px; color:#606266">
            <span v-if="changedCount === 0">AI 核验结果未做修改，点击确认直接发布。</span>
            <span v-else>已修改 <b>{{ changedCount }}</b> 项分数，确认后以修改值为准发布。</span>
          </div>
          <div style="display:flex; gap:10px; margin-top:10px">
            <el-button @click="drawerVisible = false" :disabled="confirming">取消</el-button>
            <el-button type="primary" :loading="confirming" @click="confirmReview">
              {{ changedCount > 0 ? '修改后确认发布' : '确认发布' }}
            </el-button>
          </div>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { Refresh, CircleCheck, CircleClose } from '@element-plus/icons-vue'
import { verificationApi, type PendingReviewItem, type ReviewDetail } from '@/api/verification'

const loading = ref(false)
const list = ref<PendingReviewItem[]>([])
const drawerVisible = ref(false)
const currentReview = ref<ReviewDetail | null>(null)
const confirming = ref(false)
const expandedKeys = ref<string[]>([])
const modifications = reactive<Record<string, { new_score: number; comment: string }>>({})

const changedCount = computed(() => {
  if (!currentReview.value) return 0
  return currentReview.value.pre_review_summary.by_item.filter(q => scoreChanged(q)).length
})

function scoreChanged(q: { item_id: string; score: number }) {
  const mod = modifications[q.item_id]
  return mod !== undefined && mod.new_score !== q.score
}

function onScoreChange(_q: { item_id: string; score: number }) {
  // reactive 已自动触发重计算
}

function typeLabel(type: string) {
  const map: Record<string, string> = {
    rule_check: '规则/勾稽',
    reasoning:  'LLM 推理',
    anomaly:    '异常识别',
  }
  return map[type] ?? type
}

function typeTagType(type: string) {
  const map: Record<string, string> = {
    rule_check: '',
    reasoning:  'warning',
    anomaly:    'danger',
  }
  return (map[type] ?? '') as '' | 'success' | 'warning' | 'danger' | 'info'
}

async function fetchList() {
  loading.value = true
  try {
    const { data } = await verificationApi.getPendingReviews()
    list.value = data.items
  } finally {
    loading.value = false
  }
}

async function openReview(jobId: string) {
  const { data } = await verificationApi.getJobReviewReviewer(jobId)
  currentReview.value = data
  for (const q of data.pre_review_summary?.by_item ?? []) {
    modifications[q.item_id] = { new_score: q.score, comment: '' }
  }
  expandedKeys.value = (data.pre_review_summary?.by_item ?? [])
    .filter(q => q.needs_review)
    .map(q => q.item_id)
  drawerVisible.value = true
}

async function confirmReview() {
  if (!currentReview.value) return
  confirming.value = true
  try {
    const items = currentReview.value.pre_review_summary.by_item ?? []
    const changedMods = items
      .filter(q => scoreChanged(q))
      .map(q => ({
        item_id:   q.item_id,
        new_score: modifications[q.item_id].new_score,
        comment:   modifications[q.item_id].comment || undefined,
      }))
    const action = changedMods.length > 0 ? 'modify' : 'approve'
    await verificationApi.confirmReview(currentReview.value.job_id, {
      action,
      modifications: changedMods,
    })
    ElMessage.success('核验结果已发布')
    drawerVisible.value = false
    fetchList()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail ?? '发布失败，请重试')
  } finally {
    confirming.value = false
  }
}

onMounted(fetchList)
</script>

<style scoped>
.review-view { max-width: 1100px; }
.q-title-row { display: flex; align-items: center; gap: 0; }
.q-no { font-weight: 600; }
.q-detail { padding: 4px 0 8px 0; font-size: 14px; line-height: 1.8; display: flex; flex-direction: column; gap: 10px; }
.q-section { display: flex; flex-direction: column; gap: 2px; }
.q-row { display: flex; gap: 24px; }
.q-col { flex: 1; display: flex; flex-direction: column; gap: 2px; }
.q-label { font-size: 12px; color: #909399; font-weight: 600; text-transform: uppercase; letter-spacing: 0.5px; }
.q-content { background: #f5f7fa; border-radius: 4px; padding: 6px 10px; white-space: pre-wrap; word-break: break-all; }
.q-answer { background: #f5f7fa; border-radius: 4px; padding: 6px 10px; white-space: pre-wrap; word-break: break-all; min-height: 32px; }
.q-answer.correct { background: #f0f9eb; color: #529b2e; }
.q-feedback { color: #606266; padding: 4px 0; white-space: pre-wrap; }
.point-row { display: flex; align-items: center; font-size: 13px; padding: 2px 0; }
.q-modify-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 8px 10px; background: #fafafa; border-radius: 4px; border: 1px solid #e4e7ed; }
.action-bar { margin-top: 24px; padding-top: 16px; border-top: 1px solid #e4e7ed; }
</style>
