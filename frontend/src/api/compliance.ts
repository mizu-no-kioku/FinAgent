import client from './client'

export interface ComplianceUploadResponse {
  review_id: string
  status: string
  message: string
}

export interface RiskDimension {
  key: string
  dimension: string
  score: number
  weight: number
  issues: string[]
  suggestions: string[]
}

export interface RiskIssue {
  priority: 'high' | 'medium' | 'low'
  dimension: string
  description: string
  location: string
  suggestion: string
}

export interface ComplianceSummary {
  highlights: string[]
  core_improvements: string[]
  overall_comment: string
  disposition: string
}

export interface ReviewDetail {
  review_id: string
  status: 'processing' | 'done' | 'failed'
  error_msg?: string
  weighted_score?: number
  dimension_scores?: RiskDimension[]
  issues?: RiskIssue[]
  summary?: ComplianceSummary
}

export interface ReviewListItem {
  review_id: string
  status: string
  created_at: string
  weighted_score?: number
}

export const complianceApi = {
  upload: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return client.post<ComplianceUploadResponse>('/compliance/upload', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },

  getReview: (reviewId: string) =>
    client.get<ReviewDetail>(`/compliance/reviews/${reviewId}`),

  listReviews: () =>
    client.get<{ items: ReviewListItem[]; total: number }>('/compliance/reviews'),

  deleteReview: (reviewId: string) =>
    client.delete(`/compliance/reviews/${reviewId}`),
}
