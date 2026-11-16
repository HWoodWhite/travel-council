import type { ApiValidationIssue, RequestValidationIssue, ValidationIssue } from '../types/api'

interface ApiErrorOptions {
  statusCode?: number
  code?: string
  issues?: ApiValidationIssue[]
  detail?: unknown
}

/** Still an Error so existing page catch handlers can keep using error.message. */
export class ApiError extends Error {
  readonly statusCode: number | undefined
  readonly code: string | undefined
  readonly issues: ApiValidationIssue[]
  readonly detail: unknown

  constructor(message: string, options: ApiErrorOptions = {}) {
    super(message)
    this.name = 'ApiError'
    this.statusCode = options.statusCode
    this.code = options.code
    this.issues = options.issues || []
    this.detail = options.detail
    Object.setPrototypeOf(this, ApiError.prototype)
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isBusinessIssue(value: unknown): value is ValidationIssue {
  return isRecord(value)
    && typeof value.code === 'string'
    && (value.severity === 'warning' || value.severity === 'error')
    && typeof value.message === 'string'
    && (value.node_id === null || typeof value.node_id === 'string')
}

function isRequestIssue(value: unknown): value is RequestValidationIssue {
  return isRecord(value)
    && Array.isArray(value.loc)
    && value.loc.every((part) => typeof part === 'string' || typeof part === 'number')
    && typeof value.msg === 'string'
    && typeof value.type === 'string'
}

function readIssues(value: unknown): ApiValidationIssue[] {
  if (!Array.isArray(value)) return []
  return value.filter((issue): issue is ApiValidationIssue => isBusinessIssue(issue) || isRequestIssue(issue))
}

function issueMessage(issue: ApiValidationIssue): string {
  if ('message' in issue) return issue.message
  const location = issue.loc.join('.')
  return location ? `${location}: ${issue.msg}` : issue.msg
}

/** Supports legacy detail strings, C business errors, and FastAPI 422 arrays. */
export function parseApiError(statusCode: number, payload: unknown): ApiError {
  const detail = isRecord(payload) && 'detail' in payload ? payload.detail : payload
  const issues = readIssues(isRecord(detail) ? detail.issues : detail)
  const code = isRecord(detail) && typeof detail.code === 'string' ? detail.code : undefined
  const message = typeof detail === 'string'
    ? detail.trim()
    : isRecord(detail) && typeof detail.message === 'string' ? detail.message.trim() : ''

  return new ApiError(message || issues.map(issueMessage).join('；') || `请求失败：${statusCode}`, {
    statusCode,
    code,
    issues,
    detail,
  })
}

export function parseNetworkError(error: unknown): ApiError {
  const message = isRecord(error) && typeof error.errMsg === 'string' ? error.errMsg.trim() : ''
  return new ApiError(message || '无法连接后端', { code: 'network_error', detail: error })
}
