import { request } from '../request'

export const decisionApi = {
  list: (tripId: string) => request<unknown[]>(`/api/trips/${tripId}/decisions`),
  confirm: (tripId: string, decisionId: string, content: string) =>
    request<void>(`/api/trips/${tripId}/decisions/${decisionId}/confirm`, {
      method: 'POST',
      data: { content },
    }),
}
