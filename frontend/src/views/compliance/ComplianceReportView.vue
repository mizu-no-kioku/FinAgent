<template>
  <div class="compliance-report">
    <el-page-header @back="router.push('/compliance')" title="返回" content="合规风险审查报告" />

    <div v-if="loading" style="margin-top: 24px">
      <el-skeleton :rows="10" animated />
    </div>

    <template v-else-if="review?.status === 'done' && review.dimension_scores">
      <el-card style="margin: 16px 0; text-align: center">
        <div class="total-score">{{ review.weighted_score?.toFixed(1) }}</div>
        <div class="total-label">综合风险分（0-100，分数越高风险越高）</div>
        <div class="total-comment" v-if="review.summary?.overall_comment">
          {{ review.summary.overall_comment }}
        </div>
      </el-card>

      <el-row :gutter="16" style="margin-bottom: 16px">
        <el-col
          :span="8"
          v-for="dim in review.dimension_scores"
          :key="dim.key"
          style="margin-bottom: 16px"
        >
          <RiskDimensionCard
            :dimension="dim.dimension"
            :score="dim.score"
            :weight="dim.weight"
            :issues="dim.issues"
            :suggestions="dim.suggestions"
          />
        </el-col>
      </el-row>

      <el-card v-if="review.issues?.length" style="margin-bottom: 16px">
        <template #header>风险问题清单（按优先级排序）</template>
        <el-table :data="review.issues" size="small">
          <el-table-column label="优先级" width="80">
            <template #default="{ row }">
              <el-tag :type="priorityType(row.priority)" size="small">{{ row.priority }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="dimension" label="维度" width="100" />
          <el-table-column prop="description" label="问题描述" />
          <el-table-column prop="location" label="原文位置" width="160" />
          <el-table-column prop="suggestion" label="整改建议" />
        </el-table>
      </el-card>

      <el-card v-if="review.summary">
        <template #header>综合结论</template>
        <el-row :gutter="16">
          <el-col :span="12">
            <div class="summary-section">
              <div class="summary-title">✅ 合规优势</div>
              <ul>
                <li v-for="(h, i) in review.summary.highlights" :key="i">{{ h }}</li>
              </ul>
            </div>
          </el-col>
          <el-col :span="12">
            <div class="summary-section">
              <div class="summary-title">🔧 核心改进项</div>
              <ul>
                <li v-for="(c, i) in review.summary.core_improvements" :key="i">{{ c }}</li>
              </ul>
            </div>
          </el-col>
        </el-row>
        <div class="disposition" v-if="review.summary.disposition">
          <b>处置建议：</b>{{ review.summary.disposition }}
        </div>
      </el-card>
    </template>

    <el-card v-else-if="review?.status === 'processing'" style="margin-top: 16px; text-align: center">
      <el-icon class="is-loading" style="font-size: 32px; color: #1677ff"><Loading /></el-icon>
      <p>AI 正在审查中，请稍候...</p>
      <p style="color: #8c8c8c; font-size: 13px">通常需要 30-60 秒</p>
      <p v-if="transientError" style="color: #d46b08; font-size: 13px">{{ transientError }}</p>
    </el-card>

    <el-card v-else-if="review?.status === 'failed'" style="margin-top: 16px; text-align: center">
      <el-result icon="error" title="审查失败" :sub-title="review?.error_msg || '请重新上传文件'">
        <template #extra>
          <el-button type="primary" @click="router.push('/compliance')">重新上传</el-button>
        </template>
      </el-result>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Loading } from '@element-plus/icons-vue'
import { complianceApi, type ReviewDetail } from '@/api/compliance'
import RiskDimensionCard from '@/components/compliance/RiskDimensionCard.vue'

const route = useRoute()
const router = useRouter()
const loading = ref(true)
const review = ref<ReviewDetail | null>(null)
const transientError = ref('')
let pollTimer: ReturnType<typeof setTimeout> | null = null
let mounted = false

function priorityType(p: string) {
  if (p === 'high') return 'danger'
  if (p === 'medium') return 'warning'
  return 'info'
}

async function fetchReview() {
  if (!mounted) return
  try {
    const { data } = await complianceApi.getReview(route.params.reviewId as string)
    if (!mounted) return
    transientError.value = ''
    review.value = data
    if (data.status !== 'processing') stopPoll()
  } catch {
    if (mounted) transientError.value = '服务短暂不可用，正在自动重试...'
  } finally {
    if (mounted) loading.value = false
  }
}

function stopPoll() {
  if (pollTimer) { clearTimeout(pollTimer); pollTimer = null }
}

onMounted(() => {
  mounted = true
  fetchReview()
  const schedulePoll = () => {
    if (!mounted) return
    pollTimer = setTimeout(async () => {
      await fetchReview()
      if (mounted && (!review.value || review.value.status === 'processing')) {
        schedulePoll()
      }
    }, 5_000)
  }
  schedulePoll()
})
onUnmounted(() => {
  mounted = false
  stopPoll()
})
</script>

<style scoped>
.compliance-report { max-width: 1100px; }
.total-score { font-size: 56px; font-weight: 700; color: #fa541c; line-height: 1; }
.total-label { font-size: 14px; color: #8c8c8c; margin: 4px 0 8px; }
.total-comment { font-size: 14px; color: #595959; max-width: 600px; margin: 0 auto; }
.summary-section { margin-bottom: 12px; }
.summary-title { font-weight: 500; margin-bottom: 6px; }
.summary-section ul { padding-left: 20px; margin: 0; font-size: 14px; line-height: 1.8; }
.disposition { margin-top: 12px; font-size: 14px; color: #595959; }
</style>
