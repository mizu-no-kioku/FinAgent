<template>
  <div class="verification-submit">
    <el-card>
      <template #header>
        <span>📊 提交财务数据核验</span>
      </template>

      <el-form :model="form" label-width="110px" style="max-width: 600px">
        <el-form-item label="核验项目 ID">
          <el-input v-model="form.projectId" placeholder="请输入核验项目 ID（由制度管理员提供）" />
        </el-form-item>
        <el-form-item label="财务数据文件">
          <el-upload
            ref="uploadRef"
            :auto-upload="false"
            :limit="1"
            accept=".xlsx,.xls,.csv,.pdf"
            :on-change="handleFileChange"
            :on-remove="() => (form.file = null)"
          >
            <el-button :icon="Upload">选择文件</el-button>
            <template #tip>
              <div class="upload-tip">支持 .xlsx / .xls / .csv / .pdf，最大 20MB</div>
            </template>
          </el-upload>
        </el-form-item>
        <el-form-item>
          <el-button
            type="primary"
            :loading="loading"
            :disabled="!form.projectId || !form.file"
            @click="handleSubmit"
          >
            提交核验
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card style="margin-top: 16px">
      <template #header>
        <span>历史核验记录</span>
      </template>
      <el-empty v-if="!recentJobs.length" description="暂无核验记录" />
      <el-table v-else :data="recentJobs" size="small">
        <el-table-column prop="project_title" label="核验项目" />
        <el-table-column prop="submitted_at" label="提交时间" width="180" />
        <el-table-column label="状态" width="140">
          <template #default="{ row }">
            <el-tag :type="statusType(row.status)" size="small">{{ statusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button
              text
              type="primary"
              size="small"
              @click="router.push(`/verification/${row.job_id}`)"
            >
              查看结果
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
import { ElMessage, type UploadFile } from 'element-plus'
import { Upload } from '@element-plus/icons-vue'
import { verificationApi, type MyJobItem } from '@/api/verification'

const router = useRouter()
const loading = ref(false)
const form = reactive({ projectId: '', file: null as File | null })
const recentJobs = ref<MyJobItem[]>([])

async function fetchJobs() {
  try {
    const { data } = await verificationApi.listMyJobs()
    recentJobs.value = data.items
  } catch {
    // 忽略
  }
}

function handleFileChange(file: UploadFile) {
  form.file = file.raw ?? null
}

function statusType(status: string) {
  if (status === 'published') return 'success'
  if (status === 'pending_review') return 'warning'
  if (status === 'submitted') return 'danger'
  return 'info'
}

function statusLabel(status: string) {
  if (status === 'published') return '已发布'
  if (status === 'pending_review') return '等待复核确认'
  if (status === 'ai_processing') return 'AI 核验中'
  if (status === 'submitted') return '处理失败，请重新提交'
  return status
}

async function handleSubmit() {
  if (!form.projectId || !form.file) return
  loading.value = true
  try {
    await verificationApi.submit(form.projectId, form.file)
    ElMessage.success('提交成功，AI 正在核验中...')
    form.projectId = ''
    form.file = null
    await fetchJobs()
  } catch {
    // 错误已由 client 拦截器处理
  } finally {
    loading.value = false
  }
}

onMounted(fetchJobs)
</script>

<style scoped>
.verification-submit { max-width: 820px; }
.upload-tip { font-size: 12px; color: #8c8c8c; margin-top: 4px; }
</style>
