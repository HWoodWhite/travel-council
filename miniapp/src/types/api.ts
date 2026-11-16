/** Shared by business responses and structured HTTP errors. */
export interface ValidationIssue {
  code: string
  severity: 'warning' | 'error'
  message: string
  node_id: string | null
}

export interface RequestValidationIssue {
  loc: Array<string | number>
  msg: string
  type: string
  input?: unknown
  ctx?: Record<string, unknown>
  url?: string
}

export type ApiValidationIssue = ValidationIssue | RequestValidationIssue

export interface BusinessErrorDetail {
  code: string
  message: string
  issues?: ValidationIssue[]
}
