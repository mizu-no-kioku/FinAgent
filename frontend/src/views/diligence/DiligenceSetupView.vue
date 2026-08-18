<template>
  <div class="diligence-setup">
    <el-card style="max-width: 600px">
      <template #header><span>🔍 开始智能尽调</span></template>

      <el-form :model="form" label-width="120px">
        <el-form-item label="尽调范围">
          <el-input
            v-model="form.targetScope"
            placeholder="例如：XX 科技有限公司 2025 年度财务尽调"
          />
        </el-form-item>
        <el-form-item label="关联合规审查（可选）">
          <el-select
            v-model="form.complianceReviewId"
            placeholder="选择已审查的合同/发票记录（可选）"
            clearable
            style="width: 100%"
          >
            <el-option
              v-for="r in complianceHistory"
              :key="r.review_id"
              :label="`${r.review_id.slice(0, 8)}... (${r.created_at})`"
              :value="r.review_id"
            />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button
            type="primary"
            :loading="loading"
            :disabled="!form.targetScope.trim()"
            @click="startDiligence"
          >
            开始尽调
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card style="margin-top: 16px; max-width: 820px">
      <template #header>
        <span>历史尽调记录</span>
        <el-button style="float: right" :icon="Refresh" circle size="small" @click="fetchHistory" />
      </template>
      <el-empty v-if="!history.length" description="暂无记录" />
      <el-table v-else :data="history" size="small">
        <el-table-column prop="target_scope" label="尽调范围" />
        <el-table-column label="财务健康评分" width="120">
          <template #default="{ row }">
            <span v-if="row.overall_score">{{ row.overall_score }}</span>
            <el-tag v-else type="info" size="small">进行中</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="row.status === 'finished' ? 'success' : 'warning'" size="small">
              {{ row.status === 'finished' ? '已完成' : '进行中' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" label="时间" width="180" />
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button
              text type="primary" size="small"
              @click="router.push(`/diligence/${row.session_id}`)"
            >
              {{ row.status === 'finished' ? '查看报告' : '继续' }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { Refresh } from '@element-plus/icons-vue'
import { diligenceApi, type SessionListItem } from '@/api/diligence'
import { complianceApi, type ReviewListItem } from '@/api/compliance'

const router = useRouter()
const loading = ref(false)
const form = reactive({ targetScope: '', complianceReviewId: '' })
const history = ref<SessionListItem[]>([])
const complianceHistory = ref<ReviewListItem[]>([])

async function startDiligence() {
  if (!form.targetScope.trim()) return
  loading.value = true
  try {
    const { data } = await diligenceApi.startSession({
      target_scope: form.targetScope,
      compliance_review_id: form.complianceReviewId || null,
    })
    router.push({ path: `/diligence/${data.session_id}`, state: { openingMessage: data.message } })
  } finally {
    loading.value = false
  }
}

async function fetchHistory() {
  try {
    const { data } = await diligenceApi.listSessions()
    history.value = data.items
  } catch { /* ignore */ }
}

onMounted(async () => {
  fetchHistory()
  try {
    const { data } = await complianceApi.listReviews()
    complianceHistory.value = data.items.filter(r => r.status === 'done')
  } catch { /* ignore */ }
})
</script>

<style scoped>
.diligence-setup { max-width: 820px; }
</style>
