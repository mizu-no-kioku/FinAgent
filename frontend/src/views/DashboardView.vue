<template>
  <div class="dashboard">
    <div class="welcome">
      <h2>欢迎回来，{{ auth.user?.username ?? auth.user?.userId }}</h2>
      <p>选择一个审核功能开始工作</p>
    </div>

    <!-- AI 助手入口（突出展示） -->
    <el-row :gutter="16" style="margin-bottom: 16px">
      <el-col :span="24">
        <el-card
          class="ai-assistant-card"
          shadow="hover"
          @click="router.push('/chat')"
        >
          <div class="ai-card-content">
            <div class="ai-card-left">
              <span class="ai-icon">✨</span>
              <div>
                <div class="ai-title">AI 审计助手</div>
                <div class="ai-desc">直接描述您的需求，AI 自动识别意图并路由到最合适的审核 Agent — 支持多 Agent 协同工作</div>
              </div>
            </div>
            <el-button type="primary" size="default">立即体验 →</el-button>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <!-- 四个独立功能入口 -->
    <el-row :gutter="16" class="feature-cards">
      <el-col :span="6" v-for="card in featureCards" :key="card.route">
        <el-card
          class="feature-card"
          shadow="hover"
          @click="router.push(card.route)"
        >
          <div class="card-icon">{{ card.icon }}</div>
          <div class="card-title">{{ card.title }}</div>
          <div class="card-desc">{{ card.desc }}</div>
          <el-button type="primary" plain size="small" style="margin-top: 12px">
            {{ card.action }}
          </el-button>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const auth = useAuthStore()

const featureCards = [
  {
    icon: '🤖',
    title: '财务制度问答',
    desc: '7×24小时即时响应财税制度问题，RAG制度库支持',
    action: '开始提问',
    route: '/fin-qa',
  },
  {
    icon: '📊',
    title: '财务数据核验',
    desc: '规则校验 + LLM 推理双轨，勾稽/异常/风险一键识别',
    action: '提交数据',
    route: '/verification',
  },
  {
    icon: '📑',
    title: '合规风险审查',
    desc: '合同/发票多维风险评分，带原文定位的整改建议',
    action: '上传文件',
    route: '/compliance',
  },
  {
    icon: '🔍',
    title: '智能尽调',
    desc: '四阶段尽调流程，输出财务健康评分与尽调报告',
    action: '开始尽调',
    route: '/diligence',
  },
]
</script>

<style scoped>
.dashboard {
  max-width: 1100px;
}
.welcome {
  margin-bottom: 24px;
}
.welcome h2 {
  margin: 0 0 4px;
  font-size: 22px;
}
.welcome p {
  margin: 0;
  color: #8c8c8c;
}
.ai-assistant-card {
  cursor: pointer;
  background: linear-gradient(135deg, #f0f7ff 0%, #e6f4ff 100%);
  border: 1px solid #bae0ff;
  transition: transform 0.2s;
}
.ai-assistant-card:hover { transform: translateY(-2px); }
.ai-card-content {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 0;
}
.ai-card-left {
  display: flex;
  align-items: center;
  gap: 16px;
}
.ai-icon { font-size: 36px; }
.ai-title {
  font-size: 17px;
  font-weight: 600;
  color: #1677ff;
  margin-bottom: 4px;
}
.ai-desc {
  font-size: 13px;
  color: #595959;
}
.feature-card {
  cursor: pointer;
  text-align: center;
  padding: 8px 0;
  transition: transform 0.2s;
}
.feature-card:hover {
  transform: translateY(-2px);
}
.card-icon {
  font-size: 40px;
  margin-bottom: 12px;
}
.card-title {
  font-size: 16px;
  font-weight: 600;
  margin-bottom: 8px;
}
.card-desc {
  font-size: 13px;
  color: #8c8c8c;
  line-height: 1.5;
  min-height: 48px;
}
</style>
