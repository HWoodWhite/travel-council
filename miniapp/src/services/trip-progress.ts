import type { TripListItem } from '../types/trip'

interface TripProgress {
  label: string
  description: string
  action: string
  destination: 'room' | 'plan'
}

export function describeTripProgress(trip: TripListItem): TripProgress {
  const version = trip.published_version
  const latest = trip.latest_planning_status
  if (trip.status === 'dissolved') {
    return { label: '', description: '旅行已解散。', action: '查看旅行记录', destination: 'room' }
  }
  if (trip.status === 'confirmed') {
    return { label: '行程已确认', description: '最终行程已确认，可以查看安排。', action: '查看最终行程', destination: 'plan' }
  }
  if (trip.status === 'awaiting_decision') {
    return { label: '待协商', description: '小队还有需要协商的事项。', action: '查看待协商事项', destination: 'room' }
  }
  if (latest === 'pending' || latest === 'running' || trip.status === 'planning' || trip.status === 'revising') {
    const targetVersion = (version ?? 0) + 1
    return {
      label: `正在生成 V${targetVersion}`,
      description: `V${targetVersion} 正在生成，可以到小队页查看进度。`,
      action: '查看生成进度',
      destination: 'room',
    }
  }
  if (latest === 'failed' || latest === 'cancelled') {
    return {
      label: version ? `修订未完成 · V${version} 可看` : '生成未完成',
      description: version ? `上次修订未完成，V${version} 仍可查看。` : '上次生成未完成，可以查看原因。',
      action: '查看原因',
      destination: 'room',
    }
  }
  if (version || trip.status === 'reviewing' || trip.status === 'manual_resolution') {
    const published = version ?? trip.current_version
    return {
      label: `V${published} 已发布`,
      description: `V${published} 已发布，可以查看行程和反馈。`,
      action: `查看 V${published} 行程`,
      destination: 'plan',
    }
  }
  if (trip.status === 'ready_to_plan') {
    return { label: '可生成行程', description: '成员需求已收齐，可以开始生成行程。', action: '查看准备进度', destination: 'room' }
  }
  const submitted = trip.members.filter((member) => member.submitted).length
  return {
    label: '需求收集',
    description: `正在收集成员需求，已有 ${submitted}/${trip.members.length} 人完成。`,
    action: '查看准备进度',
    destination: 'room',
  }
}
