import type { TripListItem } from '../types/trip'

export function describeTripProgress(trip: TripListItem) {
  const version = trip.published_version
  const latest = trip.latest_planning_status
  if (trip.status === 'dissolved') return { label: '', action: '查看旅行记录', destination: 'room' }
  if (trip.status === 'confirmed') return { label: '行程已确认', action: '查看最终行程', destination: 'plan' }
  if (trip.status === 'awaiting_decision') return { label: '待协商', action: '查看待协商事项', destination: 'room' }
  if (latest === 'pending' || latest === 'running' || trip.status === 'planning' || trip.status === 'revising') {
    return { label: version ? `正在生成 V${version + 1}` : '正在生成 V1', action: '查看生成进度', destination: 'room' }
  }
  if (latest === 'failed' || latest === 'cancelled') {
    return { label: version ? `修订未完成 · V${version} 可看` : '生成未完成', action: '查看原因', destination: 'room' }
  }
  if (version || trip.status === 'reviewing' || trip.status === 'manual_resolution') {
    const published = version ?? trip.current_version
    return { label: `V${published} 已发布`, action: `查看 V${published} 行程`, destination: 'plan' }
  }
  return { label: trip.status === 'ready_to_plan' ? '可生成行程' : '需求收集', action: '查看准备进度', destination: 'room' }
}
