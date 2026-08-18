<template>
  <div class="sidebar">
    <div class="logo">
      <span>📊 FinAgent</span>
    </div>
    <nav class="nav-list">
      <RouterLink to="/dashboard" class="nav-item" :class="{ 'nav-item--active': isActive('/dashboard') }">
        <el-icon><House /></el-icon>
        <span>首页</span>
      </RouterLink>

      <RouterLink to="/fin-qa" class="nav-item" :class="{ 'nav-item--active': isActive('/fin-qa') }">
        <el-icon><ChatDotRound /></el-icon>
        <span>财务制度问答</span>
      </RouterLink>

      <RouterLink to="/verification" class="nav-item" :class="{ 'nav-item--active': isActive('/verification') }">
        <el-icon><Document /></el-icon>
        <span>财务数据核验</span>
      </RouterLink>

      <RouterLink to="/compliance" class="nav-item" :class="{ 'nav-item--active': isActive('/compliance') }">
        <el-icon><Postcard /></el-icon>
        <span>合规风险审查</span>
      </RouterLink>

      <RouterLink to="/diligence" class="nav-item" :class="{ 'nav-item--active': isActive('/diligence') }">
        <el-icon><Microphone /></el-icon>
        <span>智能尽调</span>
      </RouterLink>

      <!-- 人工复核端菜单（仅 teacher/admin 可见） -->
      <template v-if="auth.isTeacher">
        <div class="nav-divider" />
        <RouterLink to="/review" class="nav-item" :class="{ 'nav-item--active': isActive('/review') }">
          <el-icon><EditPen /></el-icon>
          <span>核验确认</span>
        </RouterLink>
        <RouterLink to="/review/knowledge-pending" class="nav-item" :class="{ 'nav-item--active': isActive('/review/knowledge-pending') }">
          <el-icon><Collection /></el-icon>
          <span>制度库待补充</span>
        </RouterLink>
      </template>
    </nav>
  </div>
</template>

<script setup lang="ts">
import { useRoute } from 'vue-router'
import {
  House, ChatDotRound, Document, Postcard,
  Microphone, EditPen, Collection,
} from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const route = useRoute()

// 仅用于子路由高亮（纯视觉反馈，不参与导航逻辑）
// RouterLink 的 active-class 基于路由记录层级，不覆盖平级子路由（如 /compliance/:id）
function isActive(prefix: string) {
  return route.path === prefix || route.path.startsWith(prefix + '/')
}
</script>

<style scoped>
.sidebar {
  height: 100%;
  display: flex;
  flex-direction: column;
}

.logo {
  height: 56px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  font-size: 16px;
  font-weight: 600;
  border-bottom: 1px solid #ffffff1a;
  flex-shrink: 0;
}

.nav-list {
  display: flex;
  flex-direction: column;
  padding: 4px 0;
  flex: 1;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 13px 20px;
  color: #ffffffa6;
  text-decoration: none;
  font-size: 14px;
  cursor: pointer;
  transition: background-color 0.2s, color 0.2s;
  user-select: none;
}

.nav-item:hover {
  background-color: #ffffff14;
  color: #fff;
}

.nav-item--active {
  background-color: #1677ff;
  color: #fff;
}

.nav-item .el-icon {
  font-size: 16px;
  flex-shrink: 0;
}

.nav-divider {
  border: none;
  border-top: 1px solid #ffffff1a;
  margin: 8px 0;
}
</style>
