<template>
  <div class="verification-result">
    <el-page-header @back="router.push('/verification')" title="返回" content="核验结果" />

    <div v-if="loading" class="loading-state">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else-if="review">
      <el-alert
        v-if="review.pre_review_summary"
        :title="statusTitle"
        :type="statusAlertType"
        :closable="false"
        style="margin: 16px 0"
      />

      <el-row :gutter="16" style="margin-bottom: 16px">
        <el-col :span="6">
          <el-card class="score-card">
            <div class="score-num">
              {{ review.pre_review_summary?.total_score ?? '--' }}
              <span class="score-full">/ {{ review.pre_review_summary?.full_score ?? '--' }}</span>
            </div>
            <div class="score-label">{{ review.status === 'published' ? '最终核验分' : 'AI 预核验分' }}</div>
          </el-card>
        </el-col>
        <el-col :span="18" v-if="review.risk_points?.length">
          <el-card>
            <div class="risk-title">风险点</div>
            <div class="risk-tags">
              <el-tag
                v-for="rp in review.risk_points"
                :key="rp.tag"
                type="danger"
                size="small"
                style="margin: 4px"
              >
                {{ rp.tag }}（{{ rp.wrong_count }} 项）
              </el-tag>
            </div>
            <div v-if="review.risk_summary" class="risk-summary">
              {{ review.risk_summary }}
            </div>
          </el-card>
        </el-col>
      </el-row>

      <el-card>
        <template #header>逐项核验详情</template>
        <el-collapse>
          <el-collapse-item
            v-for="q in review.pre_review_summary?.by_item"
            :key="q.item_id"
            :name="q.item_id"
          >
            <template #title>
              <div class="q-title">
                <span>第 {{ q.item_no }} 项（{{ typeLabel(q.item_type) }}）</span>
                <el-tag
                  type="success"
                  size="small"
                  style="margin-left: 8px"
                >
                  {{ q.final_score ?? q.score }} / {{ q.full_score }} 分
                </el-tag>
              </div>
            </template>

            <div class="q-detail">
              <div class="q-row"><b>检查项：</b>{{ q.content }}</div>
              <div class="q-row"><b>提取数据：</b>{{ q.extracted_value }}</div>
              <div v-if="q.expected_value" class="q-row"><b>期望口径：</b>{{ q.expected_value }}</div>
              <div class="q-row"><b>AI 意见：</b>{{ q.ai_feedback }}</div>
              <div v-if="q.reviewer_comment" class="q-row reviewer-comment">
                <b>复核人批注：</b>{{ q.reviewer_comment }}
              </div>
              <div v-if="q.final_score !== undefined" class="q-row">
                <b>最终核验分：</b>{{ q.final_score }} 分
              </div>
            </div>
          </el-collapse-item>
        </el-collapse>
      </el-card>
    </template>

    <el-empty v-else description="暂无核验结果，请稍后刷新" />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { verificationApi, type ReviewDetail } from '@/api/verification'

const route = useRoute()
const router = useRouter()
const loading = ref(true)
const review = ref<ReviewDetail | null>(null)
let pollTimer: ReturnType<typeof setTimeout> | null = null

const statusTitle = computed(() => {
  if (!review.value) return ''
  if (review.value.status === 'published') return '✅ 复核人已确认发布，以下为最终核验结果'
  if (review.value.status === 'pending_review') return '⏳ AI 核验完成，等待复核人确认'
  return '🔄 AI 正在核验中，请稍候...'
})

const statusAlertType = computed(() => {
  if (review.value?.status === 'published') return 'success'
  if (review.value?.status === 'pending_review') return 'warning'
  return 'info'
})

function typeLabel(type: string) {
  const map: Record<string, string> = {
    rule_check: '规则/勾稽校验',
    reasoning:  'LLM 推理核验',
    anomaly:    '异常波动识别',
  }
  return map[type] ?? type
}

async function fetchReview() {
  try {
    const { data } = await verificationApi.getJobReview(route.params.jobId as string)
    review.value = data
    if (data.status === 'published' || data.pre_review_summary) {
      stopPoll()
    }
  } catch {
    stopPoll()
  } finally {
    loading.value = false
  }
}

function stopPoll() {
  if (pollTimer) { clearTimeout(pollTimer); pollTimer = null }
}

onMounted(() => {
  fetchReview()
  const schedulePoll = () => {
    pollTimer = setTimeout(async () => {
      await fetchReview()
      if (review.value?.status !== 'published' && !review.value?.pre_review_summary) {
        schedulePoll()
      }
    }, 8_000)
  }
  schedulePoll()
})

onUnmounted(stopPoll)
</script>

<style scoped>
.verification-result { max-width: 900px; }
.loading-state { margin-top: 24px; }
.score-card { text-align: center; padding: 8px 0; }
.score-num { font-size: 36px; font-weight: 700; color: #1677ff; }
.score-full { font-size: 18px; color: #8c8c8c; }
.score-label { font-size: 13px; color: #8c8c8c; margin-top: 4px; }
.risk-title { font-weight: 500; margin-bottom: 8px; }
.risk-tags { margin-bottom: 8px; }
.risk-summary { font-size: 13px; color: #595959; }
.q-title { display: flex; align-items: center; }
.q-detail { padding: 8px 0; }
.q-row { margin-bottom: 8px; font-size: 14px; line-height: 1.6; }
.reviewer-comment { color: #d46b08; background: #fff7e6; padding: 6px 10px; border-radius: 4px; }
</style>
