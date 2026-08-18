import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true },
    },
    {
      path: '/',
      component: () => import('@/components/layout/AppLayout.vue'),
      meta: { requiresAuth: true },
      children: [
        {
          path: '',
          redirect: '/dashboard',
        },
        {
          path: 'dashboard',
          name: 'dashboard',
          component: () => import('@/views/DashboardView.vue'),
        },
        // AI 助手（统一入口）
        {
          path: 'chat',
          name: 'chat',
          component: () => import('@/views/UnifiedChatView.vue'),
        },
        // 财务制度问答
        {
          path: 'fin-qa',
          name: 'fin-qa',
          component: () => import('@/views/fin_qa/FinQAChatView.vue'),
        },
        // 财务数据核验
        {
          path: 'verification',
          name: 'verification',
          component: () => import('@/views/verification/VerificationSubmitView.vue'),
        },
        {
          path: 'verification/:jobId',
          name: 'verification-result',
          component: () => import('@/views/verification/VerificationResultView.vue'),
        },
        // 合规风险审查
        {
          path: 'compliance',
          name: 'compliance',
          component: () => import('@/views/compliance/ComplianceUploadView.vue'),
        },
        {
          path: 'compliance/:reviewId',
          name: 'compliance-report',
          component: () => import('@/views/compliance/ComplianceReportView.vue'),
        },
        // 智能尽调
        {
          path: 'diligence',
          name: 'diligence',
          component: () => import('@/views/diligence/DiligenceSetupView.vue'),
        },
        {
          path: 'diligence/:sessionId',
          name: 'diligence-chat',
          component: () => import('@/views/diligence/DiligenceChatView.vue'),
        },
        // 人工复核端（需要 teacher/admin 角色）
        {
          path: 'review',
          name: 'review',
          component: () => import('@/views/review/ReviewerView.vue'),
          meta: { requiresTeacher: true },
        },
        {
          path: 'review/knowledge-pending',
          name: 'review-knowledge-pending',
          component: () => import('@/views/review/KnowledgePendingView.vue'),
          meta: { requiresTeacher: true },
        },
      ],
    },
    {
      path: '/:pathMatch(.*)*',
      redirect: '/dashboard',
    },
  ],
})

router.beforeEach((to, _from, next) => {
  const auth = useAuthStore()

  if (to.meta.public) {
    if (auth.isLoggedIn && to.name === 'login') return next('/dashboard')
    return next()
  }

  if (!auth.isLoggedIn) return next('/login')

  if (to.meta.requiresTeacher && !auth.isTeacher) return next('/dashboard')

  next()
})

export default router
