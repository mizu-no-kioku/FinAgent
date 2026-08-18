import client from './client'

export interface StartSessionRequest {
  target_scope: string
  compliance_review_id?: string | null
}

export interface StartSessionResponse {
  session_id: string
  target_scope: string
  status: string
  message: string
}

export interface ChatRequest {
  message: string
}

export interface ChatResponse {
  session_id: string
  reply: string
  current_stage: string
  total_turns: number
  is_finished: boolean
  report_summary?: {
    financial_health_score: number
    strengths: string[]
    risk_points: string[]
  }
}

export interface ChatDonePayload {
  type: 'done'
  reply: string
  current_stage: string
  total_turns: number
  is_finished: boolean
  report_summary?: {
    financial_health_score: number
    strengths: string[]
    risk_points: string[]
  }
}

export interface ChatStreamCallbacks {
  onToken: (chunk: string) => void
  onDone: (payload: ChatDonePayload) => void
  onError: (err: Error) => void
}

export interface DimensionEval {
  dimension: string
  score: number
  comment: string
}

export interface DiligenceReport {
  session_id: string
  target_scope: string
  financial_health_score: number
  dimensions: DimensionEval[]
  strengths: string[]
  risk_points: string[]
  overall_comment: string
  recommended_actions: string[]
  conclusion: string
}

export interface SessionListItem {
  session_id: string
  target_scope: string
  overall_score?: number
  status: string
  finished_at?: string
  created_at: string
}

export const diligenceApi = {
  startSession: (data: StartSessionRequest) =>
    client.post<StartSessionResponse>('/diligence/sessions', data),

  chat: (sessionId: string, data: ChatRequest) =>
    client.post<ChatResponse>(`/diligence/sessions/${sessionId}/chat`, data),

  chatStream(sessionId: string, message: string, callbacks: ChatStreamCallbacks): void {
    const token = localStorage.getItem('fin-agent-token') || ''
    const apiBase = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? 'http://localhost:8000'
    let doneCalled = false

    const dispatch = (line: string) => {
      if (!line.startsWith('data: ')) return
      try {
        const payload = JSON.parse(line.slice(6))
        if (payload.type === 'token') {
          callbacks.onToken(payload.content)
        } else if (payload.type === 'done') {
          doneCalled = true
          callbacks.onDone(payload as ChatDonePayload)
        } else if (payload.type === 'error') {
          doneCalled = true
          callbacks.onError(new Error(payload.message ?? '流式输出异常'))
        }
      } catch {
        // 忽略心跳、空行等非 JSON 内容
      }
    }

    fetch(`${apiBase}/api/v1/diligence/sessions/${sessionId}/chat/stream`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ message }),
    })
      .then(async (resp) => {
        if (!resp.ok || !resp.body) {
          callbacks.onError(new Error(`HTTP ${resp.status}`))
          return
        }

        const reader = resp.body.getReader()
        const decoder = new TextDecoder()
        let buffer = ''

        while (true) {
          const { done, value } = await reader.read()
          if (done) break
          buffer += decoder.decode(value, { stream: true })
          const parts = buffer.split('\n\n')
          buffer = parts.pop() ?? ''
          for (const part of parts) {
            for (const line of part.split('\n')) {
              dispatch(line)
            }
          }
        }

        if (buffer.trim()) {
          for (const line of buffer.split('\n')) {
            dispatch(line)
          }
        }
        if (!doneCalled) {
          callbacks.onError(new Error('连接已断开，未收到完整响应'))
        }
      })
      .catch((err) => {
        if (!doneCalled) callbacks.onError(err)
      })
  },

  getReport: (sessionId: string) =>
    client.get<DiligenceReport>(`/diligence/sessions/${sessionId}/report`),

  listSessions: () =>
    client.get<{ items: SessionListItem[]; total: number }>('/diligence/sessions'),
}
