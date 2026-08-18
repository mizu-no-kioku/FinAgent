import client from './client'

export interface VerificationSubmitResponse {
  job_id: string
  status: string
  message: string
}

export interface PendingReviewItem {
  job_id: string
  analyst_name: string
  project_title: string
  submitted_at: string
  pre_review: {
    total_score: number
    full_score: number
    needs_review_count: number
  }
  risk_points: Array<{ tag: string; wrong_count: number; total_count?: number; item_nos?: number[]; suggestion?: string }>
}

export interface ReviewDetail {
  job_id: string
  status: string
  student_id: string
  pre_review_summary: {
    total_score: number
    full_score: number
    by_item: Array<{
      item_id: string
      item_no: number
      item_type: string
      full_score: number
      score: number
      content?: string
      extracted_value: string
      expected_value?: string
      ai_feedback: string
      needs_review: boolean
      rule_results?: Array<{
        rule_score: number
        rule_desc: string
        passed: boolean
        missing?: string
      }>
      quality_feedback?: string[]
      reviewer_comment?: string
      final_score?: number
    }>
  }
  risk_points: Array<{ tag: string; wrong_count: number; total_count?: number; item_nos?: number[]; suggestion?: string }>
  risk_summary: string
}

export interface ConfirmRequest {
  action: 'approve' | 'modify'
  modifications: Array<{
    item_id: string
    new_score?: number
    comment?: string
  }>
}

export interface ConfirmResponse {
  job_id: string
  status: string
  final_score: number
  full_score: number
  score_rate: number
  risk_points: Array<{ tag: string; wrong_count: number; total_count?: number; item_nos?: number[]; suggestion?: string }>
  risk_summary: string
}

export interface MyJobItem {
  job_id: string
  project_id: string
  project_title: string
  status: string
  submitted_at: string
}

export const verificationApi = {
  listMyJobs: () =>
    client.get<{ items: MyJobItem[] }>('/verification/my-jobs'),

  submit: (projectId: string, file: File) => {
    const form = new FormData()
    form.append('project_id', projectId)
    form.append('file', file)
    return client.post<VerificationSubmitResponse>('/verification/submit', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  getPendingReviews: () =>
    client.get<{ items: PendingReviewItem[]; total: number }>('/verification/pending-reviews'),

  getJobReview: (jobId: string) =>
    client.get<ReviewDetail>(`/verification/my-jobs/${jobId}`),

  getJobReviewReviewer: (jobId: string) =>
    client.get<ReviewDetail>(`/verification/jobs/${jobId}/review`),

  confirmReview: (jobId: string, data: ConfirmRequest) =>
    client.post<ConfirmResponse>(`/verification/jobs/${jobId}/confirm`, data),
}
