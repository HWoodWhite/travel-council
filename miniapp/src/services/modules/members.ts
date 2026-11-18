// 成员加入目前统一通过 trips.ts 的邀请码接口完成。
// 后续成员资料、退出旅行等接口继续放在本模块，避免修改公共请求文件。
import type { Trip } from '../../types/trip'
import { request } from '../request'

export interface JoinRequest {
  user_id: string
  nickname: string
  requested_at: string
  status: 'pending' | 'approved' | 'rejected' | 'expired'
}

export const memberApi = {
  remove: (tripId: string, memberId: string) => request<Trip>(`/api/trips/${tripId}/members/${memberId}`, { method: 'DELETE' }),
  leave: (tripId: string) => request<void>(`/api/trips/${encodeURIComponent(tripId)}/membership`, { method: 'DELETE' }),
  joinRequests: (tripId: string, includeResolved = false) =>
    request<JoinRequest[]>(`/api/trips/${encodeURIComponent(tripId)}/join-requests${includeResolved ? '?include_resolved=true' : ''}`),
  reviewJoinRequest: (tripId: string, memberId: string, approve: boolean) => request<Trip>(`/api/trips/${tripId}/join-requests/${memberId}?approve=${approve}`, { method: 'POST' }),
}
