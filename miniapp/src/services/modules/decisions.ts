import type { ConfirmDecision, ConsensusRequest, DecisionRecord, RunRequest, RunView } from '../../types/business'
import { request } from '../request'

export const decisionApi = {
  startRevisionDiscussion: (tripId: string, data: RunRequest) =>
    request<DecisionRecord>(`/api/trips/${encodeURIComponent(tripId)}/revision-discussion`, { method: 'POST', data }),
  list: (tripId: string) => request<DecisionRecord[]>(`/api/trips/${encodeURIComponent(tripId)}/decisions`),
  submitConsensus: (tripId: string, decisionId: string, data: ConsensusRequest) =>
    request<RunView>(`/api/trips/${encodeURIComponent(tripId)}/decisions/${encodeURIComponent(decisionId)}/consensus`, {
      method: 'POST',
      data,
    }),
  confirm: (tripId: string, decisionId: string, data: ConfirmDecision) =>
    request<DecisionRecord>(`/api/trips/${encodeURIComponent(tripId)}/decisions/${encodeURIComponent(decisionId)}/confirm`, {
      method: 'POST',
      data,
    }),
}
