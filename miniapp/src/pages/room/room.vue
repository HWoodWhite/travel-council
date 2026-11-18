<template>
  <view class="page">
    <view v-if="loading" class="state">正在读取旅行房间…</view>
    <view v-else-if="error" class="state error"><text>{{ error }}</text><button @click="reconnectRoom">重新连接</button></view>
    <template v-else-if="trip">
      <view class="intro"><text class="label">TRIP ROOM</text><text class="title">{{ trip.title }}</text><text class="meta">{{ trip.days }} 天 · {{ trip.start_date }} {{ trip.start_time }} — {{ trip.end_date }} {{ trip.end_time }}</text></view>

      <view class="card route-card">
        <view class="card-head"><text>想去的城市</text><text class="badge">{{ hasPublishedPlan ? '以完整行程为准' : '顺序待规划' }}</text></view>
        <view v-for="stop in trip.cities" :key="stop.city" class="stop">
          <view class="index">⌖</view><view class="stop-copy"><text class="stop-city">{{ stop.city }}</text></view>
        </view>
      </view>

      <view v-if="canInvite" class="invite-card">
        <view><text class="invite-label">旅行邀请码</text><text class="invite-code">{{ trip.invite_code }}</text><text class="invite-tip">朋友也可以通过微信分享卡片直接加入</text></view>
        <view class="invite-actions"><button @click="copyInviteCode">复制邀请码</button><button class="share" open-type="share">分享给朋友</button></view>
      </view>

      <view class="card">
        <view class="card-head"><text>小队成员</text><text class="badge warn">{{ trip.members.length }} / 6 人</text></view>
        <view v-if="isOrganizer && joinRequests.length" class="join-requests">
          <text class="request-heading">重新加入申请</text>
          <view v-for="request in joinRequests" :key="request.user_id" class="request-row">
            <text>{{ request.nickname }}</text>
            <view v-if="canManage && request.status === 'pending'"><button @click="reviewRequest(request.user_id,false)">拒绝</button><button class="approve" @click="reviewRequest(request.user_id,true)">同意</button></view>
            <text v-else>{{ joinRequestDisplay[request.status] }}</text>
          </view>
        </view>
        <view v-for="member in trip.members" :key="member.id" class="member-row">
          <view class="avatar">
            <image v-if="isImageAvatar(member.avatar)" :src="resolveAssetUrl(member.avatar)" mode="aspectFill" />
            <text v-else>{{ avatarFallback(member.nickname, member.avatar) }}</text>
          </view>
          <view class="member-copy"><view><text class="member-name">{{ member.nickname }}</text><text v-if="member.role === 'organizer'" class="role-tag">发起人</text></view><text :class="['status',member.submitted?'done':'waiting']">{{ member.submitted ? '需求已提交' : '等待填写需求' }}</text></view>
          <button v-if="canManage && member.role !== 'organizer'" class="kick" @click="kickMember(member.id, member.nickname)">踢出</button>
        </view>
        <view v-if="myMember?.submitted" class="preference-submitted"><text>✓</text><text>{{ canCollect ? '您的旅行需求已提交，V1 开始生成前仍可修改' : '您的旅行需求已提交，原始需求已锁定' }}</text></view>
        <button v-if="canCollect" class="preference-button" @click="openPreference">{{ myMember?.submitted ? '修改我的旅行需求' : '填写我的旅行需求' }}</button>
        <text v-else-if="myMember && !myMember.submitted && trip.status !== 'dissolved'" class="locked-note">原始需求已锁定，后续调整请通过行程反馈与协商提出。</text>
        <text v-if="memberError" class="planning-error">{{ memberError }}</text>
        <text class="sync-tip">成员状态每 5 秒自动同步，也可以下拉刷新</text>
        <button v-if="canLeave" class="kick" :loading="leaving" :disabled="leaving" @click="leaveTrip">退出旅行</button>
      </view>

      <view class="developer-note">成员分别填写自己的需求；这里只展示完成状态，具体内容由系统统一整理。</view>
      <view v-if="myMember || trip.status === 'dissolved'" :class="['card', 'planning-card', { 'planning-failed': planningStatus === 'failed' } ]">
        <view class="card-head"><text>{{ planningTitle }}</text><text class="badge">{{ planningBadge }}</text></view>
        <text class="planning-copy">{{ planningDescription }}</text>
        <text v-if="visibleRun?.retry_count && planningStatus === 'running'" class="planning-copy">正在进行第 {{ visibleRun.retry_count }} 次内部修复。</text>
        <text v-if="visibleRun?.error && ['failed', 'cancelled'].includes(planningStatus)" class="planning-error">{{ runFailureMessage }}</text>
        <view v-if="visibleValidationIssues.length && trip.status !== 'dissolved'" class="validation-list">
          <text v-for="(issue, index) in visibleValidationIssues" :key="`${issue.code}-${index}`" :class="['validation-item', issue.severity]">{{ issue.severity === 'error' ? '需处理：' : '待核实：' }}{{ issue.message }}</text>
        </view>
        <text v-if="runError && trip.status !== 'dissolved'" class="planning-error">{{ runError }}</text>
        <text v-if="versionsError" class="planning-error">{{ versionsError }}</text>
        <view class="planning-actions">
          <button v-if="hasPublishedPlan" class="plan-button" @click="openPlan">查看{{ latestVersion ? ` V${latestVersion}` : '' }}完整行程</button>
          <button v-if="canRecoverSubmission" class="retry-button" :loading="busy" :disabled="busy || preparingGeneration" @click="generate">确认上次提交结果</button>
          <button v-if="trip.status !== 'dissolved'" class="refresh-button" :loading="refreshing || roomRefreshing" :disabled="refreshing || roomRefreshing || busy" @click="refreshPlanningStatus">刷新进度</button>
        </view>
      </view>
      <view v-if="memberDecisions.length || memberDecisionError" class="card decisions-card">
        <view class="card-head"><text>与你的地点需求有关的协商</text></view>
        <text v-if="memberDecisionError" class="planning-error">{{ memberDecisionError }}</text>
        <view v-for="decision in memberDecisions" :key="decision.id" class="decision-item">
          <text class="decision-heading">V{{ decision.target_version }} · {{ decision.status === 'confirmed' ? '发起人已确认' : '等待发起人确认' }}</text>
          <text v-for="effect in decision.effects" :key="effect.requirement + effect.term" class="decision-text">{{ memberEffectText(effect) }}</text>
          <text v-if="decision.acknowledged" class="decision-confirmed">你已知悉本次取舍</text>
          <view v-else-if="decision.status === 'confirmed'" class="decision-actions">
            <button :loading="memberDecisionBusy === decision.id" :disabled="Boolean(memberDecisionBusy)" @click="acknowledgeMemberDecision(decision)">我已知悉</button>
          </view>
        </view>
      </view>
      <view v-if="canViewDecisions" class="card decisions-card">
        <view class="card-head"><text>需要小队讨论的问题</text><text class="badge warn">发起人查看</text></view>
        <text class="planning-copy">请先在小队中讨论，再逐项填写共同结论。AI 解读生成后，需要你检查并确认；确认不会自动开始生成行程。</text>
        <view v-if="discussionFeedback.length" class="decision-original">
          <text class="decision-heading">V{{ latestVersion }} 成员反馈</text>
          <text v-for="item in discussionFeedback" :key="item.user_id" class="decision-text">
            {{ trip.members.find((member) => member.id === item.user_id)?.nickname || '小队成员' }} · {{ item.decision === 'accept' ? '认可' : '建议修改' }}{{ item.content ? `　${item.content}` : '' }}
          </text>
        </view>
        <text v-if="decisionsError" class="planning-error">{{ decisionsError }}</text>
        <text v-if="decisionUiError" class="planning-error">{{ decisionUiError }}</text>
        <text v-if="submittingConsensus" class="decision-progress">正在提交协商结论…</text>
        <text v-else-if="pendingConsensus" class="decision-progress">上次提交结果尚未确认，请先恢复这次提交，避免重复提交不同内容。</text>
        <text v-else-if="interpretationRun && ['pending', 'running'].includes(interpretationRun.status)" class="decision-progress">AI 正在解读讨论结论，请稍候。</text>
        <text v-if="interpretationRun && ['failed', 'cancelled'].includes(interpretationRun.status)" class="planning-error">本次解读未完成。{{ interpretationFailureMessage }} 请核对下方结论后重新提交。</text>
        <button v-if="pendingConsensus" class="decision-recover" :loading="submittingConsensus" :disabled="Boolean(decisionAction) || submittingConsensus || Boolean(confirmingDecisionId) || preparingGeneration" @click="recoverConsensus">确认上次协商提交结果</button>
        <view v-for="(decision, index) in decisions" :key="decision.id" class="decision-item">
          <text class="decision-question">{{ index + 1 }}. {{ decision.question }}</text>
          <template v-if="decision.option_effects?.length">
            <text class="decision-heading">请明确选择小队共同决定的取舍</text>
            <button v-for="(option, optionIndex) in decision.options" :key="optionIndex" :class="['decision-option-button', { selected: draftSelection(decision) === optionIndex }]" :disabled="decisionInputsLocked || Boolean(decisionAction) || ['interpreting', 'confirmed'].includes(decision.status)" @click="selectDecisionOption(decision, optionIndex)">{{ draftSelection(decision) === optionIndex ? '✓ ' : '' }}{{ optionIndex + 1 }}）{{ option }}</button>
            <text class="planning-copy">只有提交结论、核对解读并确认后，这项取舍才会用于后续规划。</text>
          </template>
          <text v-for="(option, optionIndex) in decision.option_effects?.length ? [] : decision.options" :key="optionIndex" class="decision-option">{{ optionIndex + 1 }}）{{ option }}</text>
          <view v-if="decision.content" class="decision-original"><text class="decision-heading">已提交的讨论结论</text><text class="decision-text">{{ decision.content }}</text></view>
          <text v-if="decision.status === 'interpreting'" class="decision-progress">此项结论正在解读，完成后会自动更新。</text>
          <view v-if="decision.interpretation" class="decision-interpretation"><text class="decision-heading">AI 对结论的解读</text><text class="decision-text">{{ decision.interpretation }}</text></view>
          <text v-if="decision.status === 'confirmed'" class="decision-confirmed">此项解读已确认</text>
          <template v-else>
            <text class="decision-heading decision-input-heading">{{ decision.content ? '修改或补充讨论结论' : '填写小队共同结论' }}</text>
            <textarea class="decision-input" :value="draftText(decision)" :maxlength="2000" :disabled="decisionInputsLocked || Boolean(decisionAction) || decision.status === 'interpreting'" placeholder="写明小队共同决定的安排，以及需要保留的条件" auto-height @input="updateDraft(decision, $event)" />
            <text class="decision-limit">{{ draftText(decision).length }} / 2000</text>
            <view v-if="draftIsStale(decision)" class="decision-stale"><text>此项记录已在其他页面更新，你的输入已保留。请先核对上方最新结论与解读。</text><button :disabled="decisionInputsLocked" @click="adoptLatestDecision(decision)">已核对最新内容，保留输入</button></view>
            <view class="decision-actions">
              <button :loading="decisionAction === `submit-${decision.id}` || (submittingConsensus && pendingConsensus?.decisionId === decision.id)" :disabled="!canSubmitDecision(decision)" @click="submitConsensus(decision)">{{ decision.status === 'interpreted' ? '重新提交并解读' : '提交结论并生成解读' }}</button>
              <button v-if="decision.status === 'interpreted' && decision.interpretation" class="confirm-interpretation" :loading="confirmingDecisionId === decision.id" :disabled="decisionInputsLocked || decisionsRefreshing || Boolean(decisionAction) || draftIsStale(decision) || draftIsDirty(decision)" @click="acknowledgeInterpretation(decision)">已核对，确认这版解读</button>
            </view>
            <text v-if="decision.status === 'interpreted' && draftIsDirty(decision)" class="planning-copy">当前输入尚未提交。请先提交修改后的结论，或恢复已提交内容，再确认对应的解读。</text>
            <button v-if="draftIsDirty(decision) && decision.content" class="restore-draft" :disabled="decisionInputsLocked || Boolean(decisionAction)" @click="restoreSubmittedContent(decision)">恢复已提交内容</button>
          </template>
        </view>
        <text v-if="!decisions.length && !decisionsError" class="planning-copy">{{ decisionsLoaded ? '暂未读取到待决策事项，请刷新进度后再操作。' : '正在读取待决策事项…' }}</text>
        <text v-if="allDecisionsConfirmed" class="decision-confirmed">全部协商解读已确认。可以按下方按钮继续生成 V{{ (publishedVersionCount || 0) + 1 }}；系统会按已确认的取舍和其他原始需求校验。</text>
      </view>
      <button v-if="canContinueGeneration" class="primary continue-generation" :loading="preparingGeneration" :disabled="preparingGeneration || Boolean(decisionAction)" @click="continueGeneration">按已确认安排{{ failedRun ? '重新' : '继续' }}生成 V{{ (publishedVersionCount || 0) + 1 }}</button>
      <button v-if="canOfferStart" class="primary" :loading="busy || preparingGeneration" :disabled="busy || preparingGeneration || isActive" @click="generate">{{ busy || preparingGeneration ? '正在提交…' : failedRun ? '重新发起生成' : '生成完整行程' }}</button>
      <view v-if="trip.status === 'dissolved'" class="dissolved-note">该旅行已被发起人解散。成员可在“旅行”页面将记录移入回收站。</view>
    </template>
  </view>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { onHide, onLoad, onPullDownRefresh, onShareAppMessage, onShow, onUnload } from '@dcloudio/uni-app'
import { api } from '../../services/api'
import { memberApi, type JoinRequest } from '../../services/modules/members'
import { planApi } from '../../services/modules/plans'
import { decisionApi } from '../../services/modules/decisions'
import { ensureLogin } from '../../services/modules/auth'
import { ApiError, resolveAssetUrl } from '../../services/request'
import { usePlanningRun } from '../../composables/usePlanningRun'
import { useDecisions } from '../../composables/useDecisions'
import { useRevisionRun } from '../../composables/useRevisionRun'
import { canContinueDecisionGeneration } from '../../services/planning-status'
import { feedbackApi } from '../../services/modules/feedback'
import type { Trip } from '../../types/contracts'
import type { DecisionRecord, MemberDecisionView, MemberPlaceEffect, RunRequest, RunStatus, RunView } from '../../types/business'
import type { FeedbackOverview } from '../../types/feedback'

const trip = ref<Trip | null>(null)
const loading = ref(true)
const error = ref('')
const tripId = ref('demo-trip')
const currentUserId = ref('')
const {
  run: planningRun, pendingRequest, busy: planningBusy, refreshing: planningRefreshing, error: planningError, isActive: planningActive,
  resume, start, pause, continueAfterDecisions,
} = usePlanningRun(tripId, currentUserId)
const {
  run: revisionRun, pendingRequest: pendingRevision, busy: revisionBusy, refreshing: revisionRefreshing,
  error: revisionError, isActive: revisionActive, resume: resumeRevision, start: startRevision, pause: pauseRevision,
} = useRevisionRun(tripId, currentUserId)
const serverRun = ref<RunView | null>(null)
const revisionFeedback = ref<FeedbackOverview | null>(null)
const run = computed(() => {
  const targetVersion = (publishedVersionCount.value || 0) + 1
  const local = targetVersion > 1 ? revisionRun.value : planningRun.value
  const remote = serverRun.value?.trip_id === tripId.value ? serverRun.value : null
  if (!remote || remote.target_version !== targetVersion) return local
  if (!local || local.target_version !== targetVersion) return remote
  if (local.id === remote.id) return Date.parse(remote.updated_at) > Date.parse(local.updated_at) ? remote : local
  return Date.parse(remote.created_at) >= Date.parse(local.created_at) ? remote : local
})
const busy = computed(() => planningBusy.value || revisionBusy.value)
const refreshing = computed(() => planningRefreshing.value || revisionRefreshing.value)
const isActive = computed(() => planningActive.value || revisionActive.value)
const runError = computed(() => (publishedVersionCount.value || 0) > 0 ? revisionError.value : planningError.value)
const generationPending = computed(() => pendingRequest.value || pendingRevision.value)
const {
  decisions, run: interpretationRun, pendingSubmission: pendingConsensus, busy: submittingConsensus,
  refreshing: decisionsRefreshing, confirmingId: confirmingDecisionId, error: decisionsError,
  loaded: decisionsLoaded, isActive: interpretationActive,
  resume: resumeDecisions, refresh: refreshDecisions, submit: submitDecision,
  confirm: confirmDecision, pause: pauseDecisions,
} = useDecisions(tripId, currentUserId)
const preparingGeneration = ref(false)
const roomRefreshing = ref(false)
const publishedVersionCount = ref<number | null>(null)
const latestVersion = ref<number | null>(null)
const versionsError = ref('')
const memberError = ref('')
const memberDecisions = ref<MemberDecisionView[]>([])
const memberDecisionError = ref('')
const memberDecisionBusy = ref('')
const leaving = ref(false)
const decisionPaneEnabled = ref(false)
const decisionAction = ref('')
const decisionUiError = ref('')
interface DecisionDraft { revision: number; text: string; selected: number | null; dirty: boolean }
const decisionDrafts = ref<Record<string, DecisionDraft>>({})
const joinRequests = ref<JoinRequest[]>([])
const joinRequestDisplay = { pending: '规划期间暂停审批', approved: '已同意', rejected: '已拒绝', expired: '已过期' }
let refreshTimer: ReturnType<typeof setInterval> | null = null
let pageVisible = false
let visibilityEpoch = 0
let roomLoad: { epoch: number; promise: Promise<boolean> } | null = null
let decisionsSessionActive = false
const myMember = computed(() => trip.value?.members.find((member) => member.id === currentUserId.value))
const isOrganizer = computed(() => Boolean(myMember.value && trip.value?.organizer_id === currentUserId.value))
const tripIsOpen = computed(() => {
  if (!trip.value || !myMember.value || trip.value.status === 'dissolved') return false
  const endAt = new Date(`${trip.value.end_date || trip.value.start_date}T${trip.value.end_time || '23:59'}:00`).getTime()
  return endAt >= Date.now()
})
const canCollect = computed(() => tripIsOpen.value && ['collecting', 'ready_to_plan'].includes(trip.value?.status || '')
  && !isActive.value && !pendingRequest.value && !busy.value)
const canInvite = computed(() => canCollect.value)
const canManage = computed(() => canCollect.value && isOrganizer.value)
const canLeave = computed(() => tripIsOpen.value && !isOrganizer.value && trip.value?.id !== 'demo-trip'
  && !['planning', 'revising'].includes(trip.value?.status || '')
  && (trip.value?.status !== 'awaiting_decision' || hasPublishedPlan.value))
const serverIsPlanning = computed(() => ['planning', 'revising'].includes(trip.value?.status || ''))
const hasPublishedPlan = computed(() => (publishedVersionCount.value || 0) > 0
  || ['reviewing', 'revising', 'manual_resolution', 'confirmed'].includes(trip.value?.status || ''))
const canViewDecisions = computed(() => decisionPaneEnabled.value && tripIsOpen.value && isOrganizer.value && trip.value?.status === 'awaiting_decision')
const discussionFeedback = computed(() => canViewDecisions.value && revisionFeedback.value?.version === latestVersion.value
  ? revisionFeedback.value.feedback : [])
const decisionInputsLocked = computed(() => !canViewDecisions.value || preparingGeneration.value || busy.value || isActive.value
  || Boolean(generationPending.value) || submittingConsensus.value || Boolean(confirmingDecisionId.value) || interpretationActive.value)
const allDecisionsConfirmed = computed(() => decisionsLoaded.value && canContinueDecisionGeneration(decisions.value, publishedVersionCount.value))
const memberDecisionsConfirmed = computed(() => {
  const published = publishedVersionCount.value
  if (isOrganizer.value || published === null) return false
  const current = memberDecisions.value.filter((decision) => decision.target_version === published + 1)
  return current.length > 0 && current.every((decision) => decision.status === 'confirmed')
})
const canContinueGeneration = computed(() => canViewDecisions.value && allDecisionsConfirmed.value && !decisionsError.value
  && !versionsError.value && publishedVersionCount.value !== null && publishedVersionCount.value < 3
  && !busy.value && !refreshing.value && !isActive.value && !generationPending.value
  && !interpretationActive.value && !decisionsRefreshing.value && !decisionAction.value)
const interpretationFailureMessage = computed(() => interpretationRun.value?.error?.replace('请使用新的 request_id 重试', '请重新提交结论') || '')
const closedRevisionRun = computed(() => trip.value?.status === 'reviewing' && run.value?.kind === 'revise'
  && ['failed', 'cancelled'].includes(run.value.status))
const failedRun = computed(() => (run.value?.status === 'failed' || run.value?.status === 'cancelled') && !closedRevisionRun.value)
const runFailureMessage = computed(() => run.value?.error?.replace('请使用新的 request_id 重试', '请重新发起生成任务') || '')
const canRecoverSubmission = computed(() => Boolean(isOrganizer.value && pendingRequest.value && !isActive.value && trip.value?.status !== 'dissolved'))
const canOfferStart = computed(() => canManage.value && !refreshing.value && publishedVersionCount.value === 0
  && !versionsError.value && !hasPublishedPlan.value && !isActive.value && !pendingRequest.value
  && run.value?.status !== 'completed' && run.value?.status !== 'waiting_for_organizer')
const visibleRun = computed(() => trip.value?.status === 'dissolved' || closedRevisionRun.value
  || (serverIsPlanning.value && !isActive.value)
  || (hasPublishedPlan.value && failedRun.value && (run.value?.target_version || 0) <= (publishedVersionCount.value || 0)) ? null : run.value)
const visibleValidationIssues = computed(() => {
  const issues = visibleRun.value?.validation_issues || []
  return [...issues.filter((issue) => issue.severity === 'error'), ...issues.filter((issue) => issue.severity !== 'error')]
})
const planningStatus = computed<RunStatus | 'not_started' | 'submission_uncertain'>(() => {
  if (trip.value?.status === 'dissolved') return 'cancelled'
  if (serverIsPlanning.value) return isActive.value ? run.value?.status || 'running' : 'running'
  if (busy.value) return 'pending'
  if (isActive.value) return run.value?.status || 'pending'
  if (trip.value?.status === 'awaiting_decision') return failedRun.value ? run.value!.status : 'waiting_for_organizer'
  if (failedRun.value && (run.value?.target_version || 0) > (publishedVersionCount.value || 0) && trip.value?.status !== 'confirmed') return run.value!.status
  if (hasPublishedPlan.value) return 'completed'
  if (failedRun.value) return run.value!.status
  if (pendingRequest.value) return 'submission_uncertain'
  return 'not_started'
})
const planningBadge = computed(() => {
  if (busy.value) return '提交中'
  if (planningStatus.value === 'waiting_for_organizer' && memberDecisionsConfirmed.value) return '你的取舍已确认'
  return {
    pending: '已提交', running: '进行中', completed: '已生成', failed: '未完成',
    cancelled: '已停止', waiting_for_organizer: '待讨论',
    not_started: '需求收集', submission_uncertain: '待确认',
  }[planningStatus.value]
})
const planningTitle = computed(() => {
  if (trip.value?.status === 'dissolved') return '旅行已解散'
  if (trip.value?.status === 'confirmed') return '最终行程已确认'
  if (planningStatus.value === 'waiting_for_organizer' && canViewDecisions.value && allDecisionsConfirmed.value) return '协商解读已确认'
  if (planningStatus.value === 'waiting_for_organizer' && memberDecisionsConfirmed.value) return '与你有关的安排已确认'
  return {
    pending: busy.value ? '正在提交生成任务' : '生成任务已提交',
    running: trip.value?.status === 'revising' ? '正在调整行程' : '正在生成完整行程',
    completed: '完整行程已生成', failed: '本次生成未完成', cancelled: '生成任务已取消',
    waiting_for_organizer: '等待发起人确认安排',
    not_started: isOrganizer.value ? '准备生成第一版行程' : '等待发起人开始规划',
    submission_uncertain: '正在确认上次提交结果',
  }[planningStatus.value]
})
const planningDescription = computed(() => {
  if (trip.value?.status === 'dissolved') return '生成已停止。已经发布的行程仍可查看。'
  if (trip.value?.status === 'confirmed') return '小队已确定执行版本，可以打开完整行程查看安排。'
  if (planningStatus.value === 'waiting_for_organizer' && canViewDecisions.value && allDecisionsConfirmed.value) return '全部解读已确认，请点击下方按钮继续生成；系统仍会检查原始需求与行程条件。'
  if (planningStatus.value === 'waiting_for_organizer' && memberDecisionsConfirmed.value) return '可以查看下方与你有关的取舍。发起人处理完本轮协商后会继续规划。'
  if (planningStatus.value === 'waiting_for_organizer') return isOrganizer.value
    ? '规划中发现需要小队取舍的问题，请查看下方事项并组织讨论。'
    : '规划暂时停在需要小队取舍的问题上，请等待发起人组织讨论。'
  if (planningStatus.value === 'running') return '行程正在处理，完成后会在这里提供查看入口。请等候结果，避免重复提交。'
  if (planningStatus.value === 'pending') return busy.value ? '正在发送生成请求，请稍候。' : '服务器已受理任务，正在等候处理；行程完成后才可查看。'
  if (planningStatus.value === 'completed') return '全体成员都可以查看已发布的完整行程。'
  if (planningStatus.value === 'failed') return '这次任务未发布新的行程。发起人可以确认原因后重新发起生成。'
  if (planningStatus.value === 'cancelled') return '本次任务已停止，未发布新的行程。'
  if (planningStatus.value === 'submission_uncertain') return '暂时没有确认服务器是否已受理。请确认上次提交结果，页面会沿用同一次提交。'
  return isOrganizer.value ? '收齐成员需求后即可开始；尚未提交的成员会在生成前再次提示。' : '成员分别提交需求后，由发起人启动规划。'
})

function isCurrentRoom(epoch: number, requestedTrip: string, requestedUser: string) {
  return pageVisible && visibilityEpoch === epoch && tripId.value === requestedTrip && currentUserId.value === requestedUser
}

function stopDecisionSession() {
  pauseDecisions()
  decisionsSessionActive = false
  decisionPaneEnabled.value = false
}

async function syncDecisionSession(epoch: number, requestedTrip: string, requestedUser: string) {
  if (!isCurrentRoom(epoch, requestedTrip, requestedUser)) return
  if (!tripIsOpen.value || !isOrganizer.value || trip.value?.status !== 'awaiting_decision') {
    stopDecisionSession()
    return
  }
  decisionPaneEnabled.value = true
  if (decisionsSessionActive) await refreshDecisions()
  else {
    decisionsSessionActive = true
    await resumeDecisions()
  }
}

watch(decisions, (records) => {
  const drafts: Record<string, DecisionDraft> = {}
  for (const decision of records) {
    const existing = decisionDrafts.value[decision.id]
    drafts[decision.id] = existing?.dirty && decision.status !== 'confirmed'
      ? existing
      : { revision: decision.revision, text: decision.content || '', selected: decision.selected_option_index ?? null, dirty: false }
  }
  decisionDrafts.value = drafts
}, { flush: 'sync' })
watch([tripId, currentUserId], () => {
  decisionDrafts.value = {}; decisionUiError.value = ''; stopDecisionSession()
  memberDecisions.value = []; memberDecisionError.value = ''; memberDecisionBusy.value = ''
}, { flush: 'sync' })

function draftText(decision: DecisionRecord) {
  if (pendingConsensus.value?.decisionId === decision.id) return pendingConsensus.value.payload.content
  return decisionDrafts.value[decision.id]?.text ?? decision.content ?? ''
}

function draftSelection(decision: DecisionRecord): number | null {
  if (pendingConsensus.value?.decisionId === decision.id) return pendingConsensus.value.payload.selected_option_index ?? null
  return decisionDrafts.value[decision.id]?.selected ?? decision.selected_option_index ?? null
}

function selectDecisionOption(decision: DecisionRecord, selected: number) {
  if (decisionInputsLocked.value || decisionAction.value || ['interpreting', 'confirmed'].includes(decision.status)) return
  const existing = decisionDrafts.value[decision.id]
  decisionDrafts.value[decision.id] = { revision: existing?.revision ?? decision.revision, text: draftText(decision), selected, dirty: true }
  decisionUiError.value = ''
}

function draftIsStale(decision: DecisionRecord) {
  const draft = decisionDrafts.value[decision.id]
  return Boolean(draft?.dirty && draft.revision !== decision.revision)
}

function draftIsDirty(decision: DecisionRecord) {
  return draftText(decision).trim() !== (decision.content || '').trim()
    || Boolean(decision.option_effects?.length) && draftSelection(decision) !== (decision.selected_option_index ?? null)
}

function updateDraft(decision: DecisionRecord, event: unknown) {
  if (decisionInputsLocked.value || decisionAction.value || decision.status === 'confirmed') return
  const value = (event as { detail?: { value?: unknown } } | null)?.detail?.value
  if (typeof value !== 'string') return
  const existing = decisionDrafts.value[decision.id]
  decisionDrafts.value[decision.id] = { revision: existing?.revision ?? decision.revision, text: value, selected: draftSelection(decision), dirty: true }
  decisionUiError.value = ''
}

function adoptLatestDecision(decision: DecisionRecord) {
  if (decisionInputsLocked.value || decisionAction.value) return
  const draft = decisionDrafts.value[decision.id]
  if (draft) decisionDrafts.value[decision.id] = { ...draft, revision: decision.revision }
}

function restoreSubmittedContent(decision: DecisionRecord) {
  if (decisionInputsLocked.value || decisionAction.value) return
  decisionDrafts.value[decision.id] = { revision: decision.revision, text: decision.content || '', selected: decision.selected_option_index ?? null, dirty: false }
  decisionUiError.value = ''
}

function canSubmitDecision(decision: DecisionRecord) {
  const text = draftText(decision).trim()
  return !decisionInputsLocked.value && !decisionsRefreshing.value && !decisionAction.value
    && !draftIsStale(decision) && !['confirmed', 'interpreting'].includes(decision.status)
    && text.length > 0 && text.length <= 2000
    && (!decision.option_effects?.length || draftSelection(decision) !== null)
}

async function fetchRoom(showLoading: boolean, epoch: number) {
  const requestedTrip = tripId.value
  const requestedUser = currentUserId.value
  if (!isCurrentRoom(epoch, requestedTrip, requestedUser)) return false
  if (showLoading) loading.value = true
  if (showLoading) error.value = ''
  try {
    const loaded = await api.getTrip(requestedTrip)
    if (!isCurrentRoom(epoch, requestedTrip, requestedUser)) return false
    trip.value = loaded
    if (loaded.status === 'dissolved') { pause(); pauseRevision(); stopRefreshing(); stopDecisionSession() }
    const owner = loaded.organizer_id === requestedUser
    const collecting = ['collecting', 'ready_to_plan'].includes(loaded.status)
    const hasBackend = requestedTrip !== 'demo-trip'
    const [versionsResult, membersResult, runResult, feedbackResult, memberDecisionsResult] = await Promise.allSettled([
      requestedTrip === 'demo-trip'
        ? Promise.resolve({ versions: [], manual_revision: 0, confirmation: null, confirmation_applies_to_original: false })
        : planApi.listVersions(requestedTrip),
      hasBackend && owner ? memberApi.joinRequests(requestedTrip, true) : Promise.resolve([]),
      hasBackend && !['dissolved', 'confirmed'].includes(loaded.status)
        ? planApi.getLatestRun(requestedTrip) : Promise.resolve(null),
      hasBackend && owner && loaded.status === 'awaiting_decision' && (publishedVersionCount.value || 0) > 0
        ? feedbackApi.getOverview(requestedTrip) : Promise.resolve(null),
      hasBackend && !collecting && loaded.status !== 'dissolved' ? decisionApi.mine(requestedTrip) : Promise.resolve([]),
    ])
    if (!isCurrentRoom(epoch, requestedTrip, requestedUser)) return false
    if (runResult.status === 'fulfilled') serverRun.value = runResult.value
    if (memberDecisionsResult.status === 'fulfilled') memberDecisions.value = memberDecisionsResult.value
    revisionFeedback.value = feedbackResult.status === 'fulfilled' ? feedbackResult.value : null
    if (versionsResult.status === 'fulfilled') {
      publishedVersionCount.value = versionsResult.value.versions.length
      latestVersion.value = versionsResult.value.versions.slice(-1)[0]?.version || null
      versionsError.value = ''
    } else {
      if (versionsResult.reason instanceof ApiError && [401, 403].includes(versionsResult.reason.statusCode || 0)) throw versionsResult.reason
      versionsError.value = versionsResult.reason instanceof Error ? versionsResult.reason.message : '暂时无法确认行程版本，请刷新后再操作。'
    }
    joinRequests.value = membersResult.status === 'fulfilled' ? membersResult.value : []
    memberError.value = membersResult.status === 'rejected' ? (membersResult.reason instanceof Error ? membersResult.reason.message : '重新加入申请暂时无法读取。') : ''
    await syncDecisionSession(epoch, requestedTrip, requestedUser)
    if (!isCurrentRoom(epoch, requestedTrip, requestedUser)) return false
    error.value = ''
    return true
  } catch (caught) {
    if (!isCurrentRoom(epoch, requestedTrip, requestedUser)) return false
    const message = caught instanceof Error ? caught.message : ''
    if ((caught instanceof ApiError && caught.statusCode === 403) || message.includes('还没有加入') || message.includes('没有加入')) {
      pause(); pauseRevision(); stopRefreshing(); stopDecisionSession(); uni.removeStorageSync('currentTripId'); uni.showToast({ title: '你已不在这场旅行中', icon: 'none' })
      error.value = '你已不在这场旅行中。'
      setTimeout(() => { if (isCurrentRoom(epoch, requestedTrip, requestedUser)) uni.switchTab({ url: '/pages/travel/travel' }) }, 500)
      return false
    }
    if (caught instanceof ApiError && [401, 404].includes(caught.statusCode || 0)) {
      pause(); pauseRevision(); stopRefreshing(); stopDecisionSession(); error.value = message; loading.value = false
      if (caught.statusCode === 401) currentUserId.value = ''
      return false
    }
    if (!trip.value || showLoading) error.value = message || '暂时无法读取旅行，请重新连接。'
    else versionsError.value = message || '暂时无法更新旅行状态，请刷新。'
    return false
  }
  finally {
    if (isCurrentRoom(epoch, requestedTrip, requestedUser)) loading.value = false
  }
}

async function loadTrip(showLoading = true): Promise<boolean> {
  const epoch = visibilityEpoch
  if (roomLoad?.epoch === epoch) return roomLoad.promise
  const entry = { epoch, promise: fetchRoom(showLoading, epoch) }
  roomLoad = entry
  try { return await entry.promise }
  finally { if (roomLoad === entry) roomLoad = null }
}

function isImageAvatar(avatar: string) {
  return /^(https?:\/\/|\/|data:|wxfile:)/.test(avatar || '')
}

function avatarFallback(nickname: string, avatar: string) {
  return nickname?.trim().slice(0, 1) || '旅'
}

function kickMember(memberId: string, nickname: string) {
  if (!canManage.value) return
  uni.showModal({ title: `踢出${nickname}？`, content: '该成员的旅行需求也会从本次旅行中移除。', success: async (result) => {
    if (!result.confirm || !canManage.value) return
    try { trip.value = await memberApi.remove(tripId.value, memberId); uni.showToast({ title: '成员已踢出', icon: 'success' }) }
    catch (error) { uni.showToast({ title: error instanceof Error ? error.message : '操作失败', icon: 'none' }) }
  } })
}

async function reviewRequest(memberId: string, approve: boolean) {
  if (!canManage.value) return
  try {
    trip.value = await memberApi.reviewJoinRequest(tripId.value, memberId, approve)
    joinRequests.value = joinRequests.value.map(item => item.user_id === memberId ? { ...item, status: approve ? 'approved' : 'rejected' } : item)
    uni.showToast({ title: approve ? '已同意加入' : '已拒绝申请', icon: 'success' })
  }
  catch (error) { uni.showToast({ title: error instanceof Error ? error.message : '审批失败', icon: 'none' }) }
}

function startRefreshing() {
  stopRefreshing()
  if (!pageVisible || trip.value?.status === 'dissolved') return
  refreshTimer = setInterval(() => loadTrip(false), 5000)
}

function stopRefreshing() {
  if (refreshTimer) clearInterval(refreshTimer)
  refreshTimer = null
}

function openPreference() {
  if (!canCollect.value) return
  uni.navigateTo({ url: `/pages/preference/preference?tripId=${tripId.value}` })
}

function confirmAction(title: string, content: string, confirmText: string) {
  return new Promise<boolean>((resolve) => uni.showModal({ title, content, confirmText, success: (result) => resolve(result.confirm), fail: () => resolve(false) }))
}

async function leaveTrip() {
  if (!pageVisible || !canLeave.value || leaving.value) return
  const epoch = visibilityEpoch, requestedTrip = tripId.value, requestedUser = currentUserId.value
  leaving.value = true
  try {
    const content = hasPublishedPlan.value
      ? '退出后将失去这场旅行的访问权限。已发布的行程会保留。'
      : '退出后将移除你本次的需求。若要重新加入，需要发起人审批。'
    if (!await confirmAction('退出这场旅行？', content, '确认退出')) return
    if (!isCurrentRoom(epoch, requestedTrip, requestedUser) || !canLeave.value) return
    await memberApi.leave(requestedTrip)
    if (!isCurrentRoom(epoch, requestedTrip, requestedUser)) return
    if (uni.getStorageSync('currentTripId') === requestedTrip) uni.removeStorageSync('currentTripId')
    stopRefreshing()
    uni.showToast({ title: '已退出旅行', icon: 'success' })
    uni.switchTab({ url: '/pages/travel/travel' })
  } catch (caught) {
    if (isCurrentRoom(epoch, requestedTrip, requestedUser)) {
      memberError.value = caught instanceof Error ? caught.message : '暂时无法退出旅行，请刷新后重试。'
    }
  } finally {
    if (tripId.value === requestedTrip && currentUserId.value === requestedUser) leaving.value = false
  }
}

function memberEffectText(effect: MemberPlaceEffect) {
  const subject = `你提交的${effect.requirement === 'must_visit' ? '必去' : '避开'}地点「${effect.term}」`
  switch (effect.outcome) {
    case 'waived': return `${subject}，本轮将放宽这项要求。`
    case 'place_selected': return `${subject}，选择${effect.place ? `「${effect.place}」` : '对应目录地点'}${effect.city ? `（${effect.city}）` : ''}。`
    case 'city_assigned': return `${subject}，安排在${effect.city}，具体地点待核实。`
    case 'kept': return `${subject}，仍保留这项要求。`
    default: return `${subject}，正在协商。`
  }
}

async function acknowledgeMemberDecision(decision: MemberDecisionView) {
  if (!pageVisible || memberDecisionBusy.value) return
  const epoch = visibilityEpoch, requestedTrip = tripId.value, requestedUser = currentUserId.value
  memberDecisionBusy.value = decision.id
  memberDecisionError.value = ''
  try {
    const acknowledged = await decisionApi.acknowledge(requestedTrip, decision.id, { expected_revision: decision.revision, acknowledged: true })
    if (isCurrentRoom(epoch, requestedTrip, requestedUser)) {
      await loadTrip(false)
      if (isCurrentRoom(epoch, requestedTrip, requestedUser)) {
        memberDecisions.value = memberDecisions.value.map((item) => item.id === acknowledged.id && item.revision === acknowledged.revision ? acknowledged : item)
      }
    }
  } catch (caught) {
    if (isCurrentRoom(epoch, requestedTrip, requestedUser)) {
      memberDecisionError.value = caught instanceof Error ? caught.message : '暂时无法记录，请刷新后重试。'
      await loadTrip(false)
    }
  } finally {
    if (tripId.value === requestedTrip && currentUserId.value === requestedUser) memberDecisionBusy.value = ''
  }
}

async function confirmV1Submission(confirmText: string): Promise<{ force: boolean; submissions?: RunRequest['expected_member_submissions'] } | null> {
  const members = trip.value?.members || []
  const pending = members.filter((member) => !member.submitted)
  if (!pending.length) return { force: false }
  const submissions = Object.fromEntries(members.map((member) => [member.id, member.submitted]))
  const names = pending.map((member) => member.nickname).join('、')
  if (!await confirmAction(`还有 ${pending.length} 名成员未提交`, `未提交：${names}。确认跳过这些成员的需求并开始生成吗？`, confirmText)) return null
  return { force: true, submissions }
}

async function submitConsensus(shownDecision: DecisionRecord) {
  if (!canSubmitDecision(shownDecision)) return
  const epoch = visibilityEpoch
  const requestedTrip = tripId.value
  const requestedUser = currentUserId.value
  const revision = shownDecision.revision
  const text = draftText(shownDecision).trim()
  const action = `submit-${shownDecision.id}`
  decisionAction.value = action
  decisionUiError.value = ''
  try {
    if (!await loadTrip(false) || !isCurrentRoom(epoch, requestedTrip, requestedUser) || !canViewDecisions.value) return
    const current = decisions.value.find((decision) => decision.id === shownDecision.id)
    if (!current || current.revision !== revision || draftIsStale(current)) {
      decisionUiError.value = '此项记录已更新。你的输入已保留，请先核对最新内容。'
      return
    }
    if (decisionInputsLocked.value || decisionsRefreshing.value || ['confirmed', 'interpreting'].includes(current.status)) return
    const selection = draftSelection(shownDecision)
    const accepted = await submitDecision(current.id, text, revision, selection)
    if (!isCurrentRoom(epoch, requestedTrip, requestedUser)) return
    if (accepted) {
      decisionDrafts.value[current.id] = { revision, text, selected: selection, dirty: false }
      await loadTrip(false)
    }
  } finally {
    if (isCurrentRoom(epoch, requestedTrip, requestedUser) && decisionAction.value === action) decisionAction.value = ''
  }
}

async function recoverConsensus() {
  if (!canViewDecisions.value || !pendingConsensus.value || decisionAction.value || submittingConsensus.value || confirmingDecisionId.value || preparingGeneration.value) return
  const epoch = visibilityEpoch
  const requestedTrip = tripId.value
  const requestedUser = currentUserId.value
  decisionAction.value = 'recover'
  decisionUiError.value = ''
  try {
    if (!await loadTrip(false) || !isCurrentRoom(epoch, requestedTrip, requestedUser) || !canViewDecisions.value) return
    await resumeDecisions()
    if (isCurrentRoom(epoch, requestedTrip, requestedUser)) await loadTrip(false)
  } finally {
    if (isCurrentRoom(epoch, requestedTrip, requestedUser) && decisionAction.value === 'recover') decisionAction.value = ''
  }
}

async function acknowledgeInterpretation(shownDecision: DecisionRecord) {
  if (decisionInputsLocked.value || decisionsRefreshing.value || decisionAction.value || shownDecision.status !== 'interpreted'
    || !shownDecision.interpretation || draftIsDirty(shownDecision) || draftIsStale(shownDecision)) return
  const epoch = visibilityEpoch
  const requestedTrip = tripId.value
  const requestedUser = currentUserId.value
  const revision = shownDecision.revision
  const interpretation = shownDecision.interpretation
  const action = `confirm-${shownDecision.id}`
  const sameInterpretation = () => {
    const latest = decisions.value.find((decision) => decision.id === shownDecision.id)
    return latest?.status === 'interpreted' && latest.revision === revision && latest.interpretation === interpretation && !draftIsDirty(latest)
  }
  decisionAction.value = action
  decisionUiError.value = ''
  try {
    if (!await loadTrip(false) || !isCurrentRoom(epoch, requestedTrip, requestedUser) || !canViewDecisions.value) return
    if (!sameInterpretation()) { decisionUiError.value = '此项解读已更新，请查看最新内容后再确认。'; return }
    if (!await confirmAction('确认这版 AI 解读？', '请确认上方解读准确表达了小队共同结论。确认后仍需单独点击继续生成行程。', '确认解读')) return
    if (!isCurrentRoom(epoch, requestedTrip, requestedUser)) return
    // A second page can replace the interpretation while the modal is open.
    if (!await loadTrip(false) || !isCurrentRoom(epoch, requestedTrip, requestedUser) || !canViewDecisions.value) return
    if (!sameInterpretation()) { decisionUiError.value = '此项解读已更新，本次确认未提交。请重新核对最新内容。'; return }
    if (decisionInputsLocked.value || decisionsRefreshing.value) return
    await confirmDecision(shownDecision.id, revision)
    if (isCurrentRoom(epoch, requestedTrip, requestedUser)) await loadTrip(false)
  } finally {
    if (isCurrentRoom(epoch, requestedTrip, requestedUser) && decisionAction.value === action) decisionAction.value = ''
  }
}

async function continueGeneration() {
  if (!pageVisible || preparingGeneration.value || !canContinueGeneration.value) return
  const epoch = visibilityEpoch
  const requestedTrip = tripId.value
  const requestedUser = currentUserId.value
  preparingGeneration.value = true
  decisionUiError.value = ''
  try {
    if (!await loadTrip(false) || !isCurrentRoom(epoch, requestedTrip, requestedUser) || !canContinueGeneration.value) return
    const baseVersion = publishedVersionCount.value!
    if (failedRun.value && !await confirmAction('重新发起生成？', runFailureMessage.value || '上一任务已经结束，是否按已确认安排重新生成？', '重新生成')) return
    let force = false
    let submissions: RunRequest['expected_member_submissions']
    if (baseVersion === 0) {
      const confirmation = await confirmV1Submission('继续生成')
      if (!confirmation) return
      force = confirmation.force
      submissions = confirmation.submissions
    } else {
      const pending = (await feedbackApi.getOverview(requestedTrip, baseVersion)).pending_member_ids
      if (pending.length) {
        if (!await confirmAction(`还有 ${pending.length} 名成员未反馈`, '确认跳过这些成员本版的反馈，按已确认的小队结论生成下一版吗？', '继续生成')) return
        force = true
      }
    }
    if (!isCurrentRoom(epoch, requestedTrip, requestedUser)) return
    if (!await loadTrip(false) || !isCurrentRoom(epoch, requestedTrip, requestedUser) || !canContinueGeneration.value) return
    if (publishedVersionCount.value !== baseVersion) { decisionUiError.value = '行程版本已更新，请核对新版本对应的讨论。'; return }
    // The planning controller also rechecks published versions and confirmations.
    const accepted = baseVersion === 0 ? await continueAfterDecisions(force, submissions) : await startRevision(baseVersion, force)
    if ((accepted || (baseVersion === 0 && planningError.value)) && isCurrentRoom(epoch, requestedTrip, requestedUser)) await loadTrip(false)
  } catch (caught) {
    if (isCurrentRoom(epoch, requestedTrip, requestedUser)) decisionUiError.value = caught instanceof Error ? caught.message : '暂时无法继续生成，请重新读取。'
  } finally {
    if (isCurrentRoom(epoch, requestedTrip, requestedUser)) preparingGeneration.value = false
  }
}

async function generate() {
  if (!pageVisible || !isOrganizer.value || busy.value || preparingGeneration.value || isActive.value || decisionAction.value || interpretationActive.value) return
  preparingGeneration.value = true
  const epoch = visibilityEpoch
  const requestedTrip = tripId.value
  const requestedUser = currentUserId.value
  try {
    if (!await loadTrip(false) || !isCurrentRoom(epoch, requestedTrip, requestedUser)) return
    if (!canRecoverSubmission.value && !canOfferStart.value) return
    const command = pendingRequest.value
    let force = command?.force ?? false
    let submissions = command?.expected_member_submissions
    if (!command) {
      if (failedRun.value && !await confirmAction('重新发起生成？', runFailureMessage.value || '上一任务已经结束。确认后将发起新的生成任务。', '重新生成')) return
      const confirmation = await confirmV1Submission('直接生成')
      if (!confirmation) return
      force = confirmation.force
      submissions = confirmation.submissions
    }
    if (!isCurrentRoom(epoch, requestedTrip, requestedUser)) return
    if (!canRecoverSubmission.value && !canOfferStart.value) return
    const accepted = await start(force, submissions)
    if ((accepted || planningError.value) && isCurrentRoom(epoch, requestedTrip, requestedUser)) await loadTrip(false)
  } finally { if (isCurrentRoom(epoch, requestedTrip, requestedUser)) preparingGeneration.value = false }
}

function openPlan() {
  if (hasPublishedPlan.value) uni.navigateTo({ url: `/pages/plan/plan?tripId=${encodeURIComponent(tripId.value)}` })
}

async function refreshPlanningStatus() {
  if (roomRefreshing.value || refreshing.value || busy.value || submittingConsensus.value || confirmingDecisionId.value) return
  roomRefreshing.value = true
  try { await reconnectRoom() }
  finally { roomRefreshing.value = false }
}

function copyInviteCode() {
  if (!trip.value || !canInvite.value) return
  uni.setClipboardData({ data: trip.value.invite_code })
}

onShareAppMessage(() => ({
  title: `加入「${trip.value?.title || '我的旅行'}」一起规划`,
  path: canInvite.value ? `/pages/join/join?inviteCode=${trip.value?.invite_code || ''}` : '/pages/travel/travel',
}))

onLoad((options) => {
  tripId.value = String(options?.tripId || 'demo-trip')
})

async function reconnectRoom() {
  const epoch = visibilityEpoch
  try {
    const user = await ensureLogin()
    if (!pageVisible || epoch !== visibilityEpoch) return
    currentUserId.value = user.id
  } catch (caught) {
    if (!pageVisible || epoch !== visibilityEpoch) return
    currentUserId.value = ''; pause(); pauseRevision(); stopRefreshing(); stopDecisionSession()
    error.value = caught instanceof Error ? caught.message : '登录暂时不可用，请重新连接。'
    loading.value = false
    return
  }
  if (!await loadTrip(!trip.value) || !pageVisible || epoch !== visibilityEpoch) return
  if (trip.value?.status !== 'dissolved' && myMember.value) { await resume(); await resumeRevision() }
  else { pause(); pauseRevision() }
  if (pageVisible && epoch === visibilityEpoch) startRefreshing()
}

watch(() => run.value?.status, (status, previous) => {
  if (pageVisible && status !== previous && status && ['completed', 'failed', 'cancelled', 'waiting_for_organizer'].includes(status)) void loadTrip(false)
})

onShow(() => { pageVisible = true; visibilityEpoch += 1; void reconnectRoom() })
function leaveRoom() {
  pageVisible = false; visibilityEpoch += 1
  stopRefreshing(); pause(); pauseRevision(); stopDecisionSession()
  roomRefreshing.value = false
  preparingGeneration.value = false
  decisionAction.value = ''
}
onHide(leaveRoom)
onUnload(leaveRoom)
onPullDownRefresh(async () => {
  try { await refreshPlanningStatus() }
  finally { uni.stopPullDownRefresh() }
})
</script>

<style scoped>
.page{min-height:100vh;padding:32rpx;background:linear-gradient(180deg,#eef8e9,#fbfdf9)}.state{padding:100rpx 30rpx;text-align:center;color:#6d786f}.state button{margin-top:30rpx;background:#20352a;color:white;border-radius:24rpx}.error{color:#b75f52}.intro{padding:18rpx 6rpx 32rpx}.label{display:block;font-size:21rpx;letter-spacing:3rpx;color:#6d786f}.title{display:block;font-size:50rpx;font-weight:800;margin-top:10rpx}.meta{display:block;color:#6d786f;font-size:25rpx;line-height:1.5;margin-top:10rpx}.card{background:white;border-radius:42rpx;padding:30rpx;margin-bottom:22rpx;box-shadow:0 14rpx 42rpx rgba(48,93,61,.09)}.route-card{background:linear-gradient(145deg,#dff2d6,#f8fcf5)}.card-head{display:flex;justify-content:space-between;align-items:center;font-size:31rpx;font-weight:800;margin-bottom:24rpx}.badge{padding:10rpx 16rpx;border-radius:99rpx;background:#dff3c9;color:#39764e;font-size:21rpx}.badge.warn{background:#fff1d9;color:#a26c22}.stop{display:flex;align-items:center;gap:20rpx;margin-top:20rpx}.index{width:76rpx;height:76rpx;border-radius:25rpx;background:#35a867;color:white;display:flex;align-items:center;justify-content:center;font-size:32rpx;font-weight:800}.stop-copy{flex:1}.stop-city{display:block;font-size:30rpx;font-weight:800}.member-row{display:flex;align-items:center;padding:16rpx 0;border-bottom:1rpx solid #edf2ea}.avatar{width:68rpx;height:68rpx;flex:0 0 auto;border-radius:50%;overflow:hidden;background:#e5f0df;display:flex;align-items:center;justify-content:center;font-size:27rpx}.avatar image{width:100%;height:100%}.member-copy{margin-left:18rpx;flex:1}.member-copy view{display:flex;align-items:center;gap:10rpx}.member-name{font-size:27rpx;font-weight:700}.role-tag{padding:5rpx 9rpx;border-radius:99rpx;background:#e2f2dd;color:#2e8150;font-size:18rpx}.status{display:block;font-size:21rpx;margin-top:5rpx}.done{color:#35a867}.waiting{color:#8b968f}.preference-button{height:76rpx;margin:23rpx 0 0;border-radius:23rpx;background:#e3f2df;color:#28784a;font-size:23rpx;font-weight:800}.sync-tip{display:block;text-align:center;margin-top:13rpx;font-size:19rpx;color:#96a099}.invite-card{background:#20352a;color:white;border-radius:42rpx;padding:30rpx;margin-bottom:22rpx;box-shadow:0 18rpx 44rpx rgba(32,53,42,.18)}.invite-label{display:block;font-size:21rpx;color:#b9ccbf}.invite-code{display:block;font-size:50rpx;letter-spacing:8rpx;font-weight:900;margin-top:6rpx}.invite-tip{display:block;font-size:21rpx;color:#b9ccbf;margin-top:5rpx}.invite-actions{display:grid;grid-template-columns:1fr 1fr;gap:14rpx;margin-top:24rpx}.invite-actions button{margin:0;border-radius:22rpx;background:#eef5eb;color:#31503d;font-size:23rpx;font-weight:800}.invite-actions button.share{background:#51a66c;color:white}.developer-note{font-size:23rpx;line-height:1.6;color:#6d786f;padding:0 10rpx 24rpx}.primary{background:#20352a;color:white;border-radius:30rpx;font-size:27rpx;font-weight:800;padding:8rpx}
.invite-actions button{height:82rpx;padding:0 20rpx;border-radius:24rpx;font-size:23rpx}.preference-button{height:92rpx;padding:0 24rpx;border-radius:28rpx;font-size:24rpx}.primary{height:92rpx;padding:0 28rpx;border-radius:28rpx;font-size:26rpx}.preference-button,.kick,.invite-actions button,.primary{display:flex;align-items:center;justify-content:center;line-height:1.2}.kick{width:82rpx;height:54rpx;flex:0 0 auto;margin:0 0 0 12rpx;padding:0;border-radius:18rpx;background:#fff0ee;color:#b9574f;font-size:18rpx;line-height:1.2}.kick::after{border:0}
.preference-submitted{min-height:92rpx;margin-top:23rpx;padding:0 24rpx;border-radius:28rpx;background:#e3f2df;color:#28784a;display:flex;align-items:center;gap:14rpx;font-size:22rpx;font-weight:800}.preference-submitted>text:first-child{width:38rpx;height:38rpx;flex:0 0 auto;border-radius:50%;background:#3fa866;color:white;display:flex;align-items:center;justify-content:center}.join-requests{margin-bottom:18rpx;padding:20rpx;border-radius:24rpx;background:#fff8e9}.request-heading{display:block;font-size:21rpx;font-weight:800;color:#8b652e;margin-bottom:10rpx}.request-row{display:flex;align-items:center;justify-content:space-between;padding:10rpx 0}.request-row>text{font-size:24rpx;font-weight:750}.request-row>view{display:flex;gap:10rpx}.request-row button{width:82rpx;height:52rpx;margin:0;padding:0;border-radius:16rpx;background:#f0e8dc;color:#756453;font-size:19rpx;display:flex;align-items:center;justify-content:center}.request-row button.approve{background:#3f9560;color:white}
.dissolved-note{padding:26rpx;border-radius:28rpx;background:#edf0ed;color:#707a73;font-size:22rpx;line-height:1.55;text-align:center}
.locked-note,.planning-copy{display:block;font-size:23rpx;line-height:1.65;color:#6d786f}.locked-note{margin-top:24rpx;padding:20rpx;background:#f1f5ee;border-radius:22rpx}.planning-card .card-head,.decisions-card .card-head{gap:16rpx;align-items:flex-start}.planning-card .badge,.decisions-card .badge{flex-shrink:0}.planning-failed{border:2rpx solid #efd8d0}.planning-error{display:block;margin-top:16rpx;font-size:23rpx;line-height:1.6;color:#b75f52;word-break:break-word}.planning-actions{display:grid;gap:14rpx;margin-top:24rpx}.planning-actions button{width:100%;min-height:82rpx;margin:0;padding:18rpx 24rpx;border-radius:24rpx;display:flex;align-items:center;justify-content:center;font-size:24rpx;line-height:1.4}.plan-button{background:#35a867;color:white;font-weight:800}.retry-button{background:#20352a;color:white;font-weight:800}.refresh-button{background:#eef5eb;color:#31503d}.primary[disabled],.planning-actions button[disabled]{opacity:.55}.validation-list{margin-top:20rpx;padding:20rpx;background:#fff8e9;border-radius:22rpx}.validation-item{display:block;font-size:22rpx;line-height:1.65;color:#8b652e}.validation-item+.validation-item{margin-top:10rpx}.validation-item.error{color:#b75f52}.decision-item{margin-bottom:20rpx;padding:22rpx;border-radius:24rpx;background:#f3f7ef}.decision-question{display:block;font-size:25rpx;font-weight:800;line-height:1.6;color:#20352a}.decision-option{display:block;margin-top:10rpx;font-size:23rpx;line-height:1.6;color:#6d786f}.decision-interpretation{display:block;margin-top:16rpx;padding-top:16rpx;border-top:1rpx solid #dce7d6;white-space:pre-wrap;font-size:23rpx;line-height:1.65;color:#31503d}.decision-confirmed{display:block;margin-top:12rpx;font-size:22rpx;font-weight:800;color:#35a867}
.decisions-card>.planning-copy{margin-bottom:24rpx}.decision-original{margin-top:20rpx;padding:20rpx;border-radius:18rpx;background:white}.decision-heading{display:block;font-size:22rpx;font-weight:800;line-height:1.6;color:#31503d}.decision-text{display:block;margin-top:10rpx;font-size:23rpx;line-height:1.7;white-space:pre-wrap;word-break:break-word}.decision-progress{display:block;margin:18rpx 0;color:#946623;font-size:23rpx;line-height:1.6}.decision-input-heading{margin-top:22rpx}.decision-input{box-sizing:border-box;width:100%;min-height:150rpx;margin-top:12rpx;padding:20rpx;border:2rpx solid #d9e6d3;border-radius:20rpx;background:white;font-size:24rpx;line-height:1.65;color:#20352a}.decision-limit{display:block;margin-top:7rpx;text-align:right;color:#8b968f;font-size:19rpx}.decision-stale{padding:18rpx;margin-top:12rpx;border-radius:18rpx;background:#fff2da;color:#8b652e;font-size:22rpx;line-height:1.6}.decision-actions{display:grid;gap:12rpx;margin-top:18rpx}.decision-actions button,.decision-recover,.decision-stale button,.restore-draft{width:100%;min-height:72rpx;margin:0;padding:14rpx 20rpx;border-radius:20rpx;display:flex;align-items:center;justify-content:center;line-height:1.5;font-size:23rpx;background:#20352a;color:white}.decision-actions .confirm-interpretation{background:#35a867}.decision-stale button,.restore-draft{margin-top:14rpx;background:#e2ecdc;color:#31503d}.decision-recover{margin:18rpx 0}.decision-actions button[disabled],.decision-recover[disabled],.decision-stale button[disabled],.restore-draft[disabled]{opacity:.5}.continue-generation{margin-bottom:24rpx}
.decision-option-button{display:block;width:100%;height:auto;margin:12rpx 0 0;padding:18rpx 20rpx;border:2rpx solid #d9e6d3;border-radius:20rpx;background:white;color:#31503d;font-size:23rpx;line-height:1.6;text-align:left;white-space:normal}.decision-option-button.selected{border-color:#35a867;background:#dff3d6;color:#215c38;font-weight:800}.decision-option-button[disabled]{opacity:.65}
</style>

