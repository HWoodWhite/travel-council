import type { ConfirmDecision, ConsensusRequest, DecisionRecord, RunView } from '../../types/business'
import { request } from '../request'

export const decisionApi = {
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
