<template>
  <div class="diligence-chat">
    <el-card style="margin-bottom: 16px; padding: 0">
      <StageProgressBar :current="currentStage" />
    </el-card>

    <template v-if="isFinished && report">
      <el-card class="report-card">
        <template #header>
          <span>📋 尽调报告 — {{ report.target_scope }}</span>
        </template>

        <el-row :gutter="16" style="margin-bottom: 16px">
          <el-col :span="6" style="text-align: center">
            <div class="overall-score">{{ report.financial_health_score }}</div>
            <div style="color: #8c8c8c; font-size: 13px">财务健康综合评分（满分 100）</div>
          </el-col>
          <el-col :span="18">
            <div class="report-comment">{{ report.overall_comment }}</div>
            <div class="report-conclusion" v-if="report.conclusion">
              <b>尽调结论：</b>{{ report.conclusion }}
            </div>
          </el-col>
        </el-row>

        <el-row :gutter="16" style="margin-bottom: 16px">
          <el-col :span="12">
            <div class="report-section-title">✅ 积极信息</div>
            <ul class="report-list">
              <li v-for="(s, i) in report.strengths" :key="i">{{ s }}</li>
            </ul>
          </el-col>
          <el-col :span="12">
            <div class="report-section-title">⚠️ 风险点</div>
            <ul class="report-list">
              <li v-for="(s, i) in report.risk_points" :key="i">{{ s }}</li>
            </ul>
          </el-col>
        </el-row>

        <el-row :gutter="16">
          <el-col :span="12">
            <div class="report-section-title">📌 后续处置建议</div>
            <el-tag
              v-for="(t, i) in report.recommended_actions"
              :key="i"
              style="margin: 4px"
            >{{ t }}</el-tag>
          </el-col>
          <el-col :span="12">
            <div class="report-section-title">🧭 下一步</div>
            <div style="font-size: 14px; color: #595959">{{ report.conclusion }}</div>
          </el-col>
        </el-row>

        <el-divider />
        <div class="report-section-title" style="margin-bottom: 12px">各维度评分</div>
        <el-row :gutter="12">
          <el-col :span="8" v-for="dim in report.dimensions" :key="dim.dimension" style="margin-bottom: 12px">
            <el-card shadow="never" style="border: 1px solid #f0f0f0">
              <div style="display: flex; justify-content: space-between; align-items: center">
                <span style="font-size: 13px">{{ dim.dimension }}</span>
                <span style="font-size: 18px; font-weight: 700; color: #1677ff">{{ dim.score }}</span>
              </div>
              <el-progress
                :percentage="dim.score"
                :show-text="false"
                :stroke-width="6"
                style="margin-top: 6px"
              />
              <div style="font-size: 12px; color: #8c8c8c; margin-top: 4px">{{ dim.comment }}</div>
            </el-card>
          </el-col>
        </el-row>

        <div style="margin-top: 16px">
          <el-button @click="router.push('/diligence')">返回列表</el-button>
        </div>
      </el-card>
    </template>

    <template v-else>
      <el-card class="chat-card">
        <div class="chat-messages" ref="messagesEl">
          <ChatBubble
            v-for="(msg, i) in messages"
            :key="i"
            :role="msg.role"
          >
            <MarkdownRenderer :content="msg.content" />
          </ChatBubble>
          <ChatBubble v-if="loading && !streamingReply" role="assistant">
            <span style="color: #8c8c8c">尽调专家思考中...</span>
          </ChatBubble>
        </div>

        <div class="chat-input-area">
          <el-input
            v-model="inputText"
            type="textarea"
            :rows="3"
            placeholder="输入财务数据或补充信息，Ctrl+Enter 发送"
            resize="none"
            :disabled="loading || isFinished"
            @keydown.ctrl.enter="sendMessage"
          />

          <div class="input-actions">
            <div style="display: flex; align-items: center; gap: 12px">
              <span style="font-size: 12px; color: #8c8c8c">第 {{ totalTurns }} 轮</span>
            </div>
            <div style="display: flex; gap: 8px; align-items: center">
              <el-button
                type="danger"
                plain
                size="small"
                :disabled="loading || isFinished"
                @click="endDiligence"
              >
                结束尽调
              </el-button>
              <el-button
                type="primary"
                :loading="loading"
                :disabled="!inputText.trim() || isFinished"
                @click="sendMessage"
              >
                发送
              </el-button>
            </div>
          </div>
        </div>
      </el-card>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, nextTick, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import ChatBubble from '@/components/chat/ChatBubble.vue'
import MarkdownRenderer from '@/components/chat/MarkdownRenderer.vue'
import StageProgressBar from '@/components/diligence/StageProgressBar.vue'
import { diligenceApi, type DiligenceReport } from '@/api/diligence'
import client from '@/api/client'

interface Message { role: 'user' | 'assistant'; content: string }

const route = useRoute()
const router = useRouter()
const sessionId = route.params.sessionId as string

const messages = ref<Message[]>([])
const inputText = ref('')
const loading = ref(false)
const streamingReply = ref(false)
const currentStage = ref('data_collection')
const totalTurns = ref(0)
const isFinished = ref(false)
const report = ref<DiligenceReport | null>(null)
const messagesEl = ref<HTMLElement>()

async function sendMessage() {
  const text = inputText.value.trim()
  if (!text || loading.value) return

  messages.value.push({ role: 'user', content: text })
  inputText.value = ''
  loading.value = true
  await scrollToBottom()

  let streamBubbleIndex = -1

  return new Promise<void>((resolve) => {
    diligenceApi.chatStream(sessionId, text, {
      onToken: async (chunk) => {
        if (streamBubbleIndex === -1) {
          messages.value.push({ role: 'assistant', content: '' })
          streamBubbleIndex = messages.value.length - 1
          streamingReply.value = true
        }
        messages.value[streamBubbleIndex].content += chunk
        await scrollToBottom()
      },
      onDone: async (meta) => {
        streamingReply.value = false
        currentStage.value = meta.current_stage
        totalTurns.value = meta.total_turns

        if (streamBubbleIndex === -1) {
          if (meta.reply) {
            messages.value.push({ role: 'assistant', content: meta.reply })
            streamBubbleIndex = messages.value.length - 1
          }
        } else if (!messages.value[streamBubbleIndex]?.content && meta.reply) {
          messages.value[streamBubbleIndex].content = meta.reply
        }

        if (meta.is_finished) {
          isFinished.value = true
          await fetchReport()
        }

        loading.value = false
        await scrollToBottom()
        resolve()
      },
      onError: async (_err) => {
        streamingReply.value = false
        if (streamBubbleIndex !== -1 && !messages.value[streamBubbleIndex]?.content) {
          messages.value.splice(streamBubbleIndex, 1)
        }
        ElMessage.error('发送失败，请重试')
        loading.value = false
        await scrollToBottom()
        resolve()
      },
    })
  })
}

async function endDiligence() {
  inputText.value = '结束尽调'
  await sendMessage()
}

async function fetchReport() {
  try {
    const res = await client.get(`/diligence/sessions/${sessionId}/report`, {
      validateStatus: (s: number) => s < 500,
    })
    if (res.status === 200) report.value = res.data
  } catch { /* ignore */ }
}

async function scrollToBottom() {
  await nextTick()
  if (messagesEl.value) {
    messagesEl.value.scrollTop = messagesEl.value.scrollHeight
  }
}

onMounted(async () => {
  const openingMessage = (history.state as any)?.openingMessage
  if (openingMessage) {
    messages.value.push({ role: 'assistant', content: openingMessage })
  }

  try {
    const res = await client.get(`/diligence/sessions/${sessionId}/report`, {
      validateStatus: (s: number) => s < 500,
    })
    if (res.status === 200 && res.data?.financial_health_score) {
      isFinished.value = true
      report.value = res.data
      currentStage.value = 'report_ready'
    }
  } catch { /* ignore */ }
})
</script>

<style scoped>
.diligence-chat { max-width: 920px; }
.chat-card { display: flex; flex-direction: column; }
.chat-messages {
  height: calc(100vh - 56px - 48px - 120px - 200px);
  overflow-y: auto;
  padding: 8px 0;
}
.chat-input-area { border-top: 1px solid #f0f0f0; padding-top: 12px; margin-top: 12px; }
.input-actions {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 8px;
}
.overall-score { font-size: 52px; font-weight: 700; color: #1677ff; line-height: 1; }
.report-comment { font-size: 14px; color: #595959; line-height: 1.8; }
.report-conclusion { margin-top: 8px; font-size: 14px; color: #595959; }
.report-section-title { font-weight: 500; margin-bottom: 8px; }
.report-list { padding-left: 20px; margin: 0; font-size: 14px; line-height: 1.8; }
.report-card { margin-bottom: 16px; }
</style>
