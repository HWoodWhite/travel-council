import type { ConfirmDecision, ConsensusRequest, DecisionRecord, MemberDecisionView, RunRequest, RunView } from '../../types/business'
import { request } from '../request'

export const decisionApi = {
  startRevisionDiscussion: (tripId: string, data: RunRequest) =>
    request<DecisionRecord>(`/api/trips/${encodeURIComponent(tripId)}/revision-discussion`, { method: 'POST', data }),
  list: (tripId: string) => request<DecisionRecord[]>(`/api/trips/${encodeURIComponent(tripId)}/decisions`),
  mine: (tripId: string) => request<MemberDecisionView[]>(`/api/trips/${encodeURIComponent(tripId)}/decisions/mine`),
  acknowledge: (tripId: string, decisionId: string, data: ConfirmDecision) =>
    request<MemberDecisionView>(`/api/trips/${encodeURIComponent(tripId)}/decisions/${encodeURIComponent(decisionId)}/acknowledge`, { method: 'POST', data }),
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
