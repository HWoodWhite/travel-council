<template>
  <view class="page">
    <view class="page-actions">
      <button class="back-button" @click="openRoom">{{ tripId ? '返回小队' : '返回旅行列表' }}</button>
      <button class="refresh-button" :loading="refreshing" :disabled="refreshing || feedbackBusy || revisionBusy || confirmationBusy || Boolean(pageAction)" @click="refreshPlan(true)">重新读取</button>
    </view>
    <view v-if="versionOverview && versionOverview.versions.length" class="version-card">
      <view class="feedback-head"><text>已发布版本</text><text class="feedback-badge">当前 V{{ latestVersionEntry?.version }}</text></view>
      <view class="version-tabs"><button v-for="entry in versionOverview.versions" :key="entry.plan_id" :class="{ selected: (selectedVersion === null ? latestVersionEntry?.version : selectedVersion) === entry.version }" :disabled="versionSwitchLocked" @click="selectVersion(entry.version === latestVersionEntry?.version ? null : entry.version)">V{{ entry.version }}{{ entry.version === latestVersionEntry?.version ? ' · 当前' : ' · 历史' }}</button></view>
    </view>
    <view v-if="selectedVersion !== null" class="history-banner">
      <text>正在查看 V{{ selectedVersion }} 历史版本</text><text>历史版本仅供查看。反馈、修订和最终确认均针对当前版本。</text>
      <text v-if="latestVersionEntry">当前已发布 V{{ latestVersionEntry.version }}，历史内容不会随刷新自动切换。</text>
      <button :disabled="versionSwitchLocked" @click="selectVersion(null)">返回当前版本</button>
    </view>
    <view v-if="loading && !activePlan" class="state">正在读取旅行与完整行程…</view>
    <view v-if="error" :class="['read-error', activePlan ? 'sync-error' : '']">
      <text>{{ activePlan ? '本次同步未完成，保留上次读取的行程' : '暂时无法读取行程' }}</text>
      <text>{{ error }}</text>
    </view>
    <view v-if="selectedVersion === null && stage && (!error || activePlan) && !loading" :class="['stage-card', stage.tone]">
      <text>{{ stage.title }}</text>
      <text>{{ stage.description }}</text>
      <button v-if="trip && ['planning','revising','awaiting_decision','manual_resolution'].includes(trip.status)" @click="openRoom">查看小队状态</button>
    </view>
    <template v-if="activePlan">
      <view class="summary">
        <view class="recommend">{{ isViewingCurrent ? '当前行程' : '历史行程' }} · V{{ activePlan.version }}<text v-if="manualRevision"> · 人工修订 {{ manualRevision }}</text></view>
        <text class="plan-name">{{ activePlan.name }}</text>
        <text class="plan-summary">{{ activePlan.summary }}</text>
        <view class="metrics"><view><text>{{ activePlan.score }}</text><text>综合评分</text></view><view><text>¥{{ activePlan.estimated_cost_per_member }}</text><text>{{ activePlan.cost_status === 'unverified' ? '已计入费用（含估算），预算仍待核实' : '人均估算' }}</text></view><view><text>{{ paceText }}</text><text>旅行节奏</text></view></view>
        <text v-if="activePlan.days.some(day => day.transfers?.length)" class="plan-summary">已计入人均交通参考费 ¥{{ activePlan.transport_cost_per_member ?? 0 }}</text>
      </view>

      <scroll-view class="day-tabs" scroll-x>
        <button v-for="day in activePlan.days" :key="day.day" :class="['day-tab',day.day===activeDay?'active':'']" @click="activeDay=day.day">Day {{ day.day }}</button>
      </scroll-view>

      <view v-if="currentDay" class="city-card"><view><text>DAY {{ currentDay.day }} · {{ currentDay.city }}</text><text>{{ currentDay.theme }}</text></view><text class="city-emoji">{{ currentDay.city === '顺德' ? '🥢' : currentDay.city === '佛山' ? '🦁' : '🏮' }}</text></view>
      <view v-if="currentDay" class="timeline">
        <view v-for="node in currentDay.nodes" :key="node.id" class="node">
          <view :class="['dot',node.type==='intercity_transport'?'transport':'']">{{ node.type === 'intercity_transport' ? '↗' : '•' }}</view>
          <view class="node-card"><text class="time">{{ node.start_time }}–{{ node.end_time }}</text><text class="node-title">{{ node.title }}{{ isUnverifiedLocation(node) ? ' · 地点待核实' : '' }}</text><text class="node-copy">{{ node.description }} · {{ nodeCostText(node) }}</text><text v-if="node.inspirations.length" class="inspiration">♥ 小红书相关灵感</text><button v-if="feedbackContextAllowed" class="node-feedback" :disabled="formLocked" @click="commentOnNode(node.id)">反馈此安排</button>
          </view>
        </view>
      </view>
      <view v-if="currentDay?.transfers?.length" class="travel-options route-list">
        <text class="travel-heading">交通方案</text>
        <view v-for="leg in currentDay.transfers" :key="leg.to_node_id" class="route-group">
          <text class="route-title">{{ leg.from_title }} → {{ leg.to_title }}</text>
          <text class="travel-option">{{ leg.departure_time }} 出发 · {{ leg.selected_mode ? '推荐' + travelModeLabels[leg.selected_mode] : '路线待核实' }}{{ leg.adjusted_minutes ? ` · 后续安排顺延 ${leg.adjusted_minutes} 分钟` : '' }}</text>
          <text v-for="option in leg.options" :key="option.mode" :class="['travel-option', { 'route-selected': leg.selected_mode === option.mode }]">
            {{ travelModeLabels[option.mode] }} · {{ option.duration_minutes == null ? '耗时待核实' : `预计 ${option.duration_minutes} 分钟` }} · {{ option.reference_cost_per_member_cny == null ? '费用待核实' : `人均参考 ¥${option.reference_cost_per_member_cny}` }}
            <text v-if="option.mode !== 'walking' && option.walking_minutes != null"> · 步行合计 {{ option.walking_minutes }} 分钟</text>
            <text v-if="option.mode !== 'walking' && option.max_continuous_walking_minutes != null"> · 最长连续步行 {{ option.max_continuous_walking_minutes }} 分钟</text>
          </text>
          <text v-if="leg.selected_mode === 'driving'" class="travel-option">驾车费用按高德打车参考价估算，每车最多 4 人，按小队人数均摊。</text>
        </view>
      </view>
      <view v-if="activePlan.warnings.length" class="warnings">
        <text class="warnings-title">待核实与提醒（{{ warningGroups.length }} 类）</text>
        <text class="warnings-description">按问题汇总，展开可查看涉及的地点、路段和全部来源说明。已知冲突需先调整，接受提醒不代表资料已核实。</text>
        <view v-for="group in warningGroups" :key="group.id" class="warning" :class="{ 'needs-action': group.requiresAction }">
          <text>{{ group.requiresAction ? '需先处理 · ' : '' }}{{ group.title }} · {{ group.items.length }} 项</text>
          <text class="warnings-description">{{ group.summary }}</text>
          <button class="warning-toggle" @click="toggleWarningGroup(group.id)">{{ expandedWarningGroups.includes(group.id) ? '收起详情' : '展开详情' }}</button>
          <view v-if="expandedWarningGroups.includes(group.id)">
            <view v-for="item in group.items" :key="item.id" class="warning-item">
              <text class="warning-detail">{{ item.subject }} · {{ item.label }}</text>
              <text class="warnings-description">{{ item.action }}</text>
              <text v-for="detail in item.details" :key="detail" class="warning-detail">· {{ detail }}</text>
            </view>
          </view>
        </view>
      </view>
      <view v-if="displayedConfirmation" class="feedback-card confirmation-record">
        <view class="feedback-head"><text>此版行程已确认</text><text class="feedback-badge">{{ displayedConfirmation.confirmation.direct_lock ? '发起人直接锁定' : '全员接受后确认' }}</text></view>
        <text class="feedback-note">{{ displayedConfirmation.confirmation.unanimous ? '确认时，全体成员均已接受。' : '确认时并非全体成员一致接受，发起人已直接锁定此版行程。' }}</text>
        <text class="feedback-note">确认时间：{{ formatConfirmationTime(displayedConfirmation.confirmation.confirmed_at) }}</text>
        <text v-if="displayedConfirmation.appliesToOriginal" class="confirmation-caveat">原确认记录针对人工修改前的行程。当前已有人工修订 {{ displayedConfirmation.manualRevision }} 次，不能据此认定成员已接受修改后的安排。</text>
        <text class="feedback-note">已停止本版反馈与 AI 修订，请继续留意全部待核实提醒。</text>
        <button v-if="canOfferManualEdit" class="manual-edit" :disabled="versionSwitchLocked || refreshing" @click="openManualEdit">编辑已确认行程</button>
        <text v-if="canOfferManualEdit" class="feedback-note">手工保存会增加人工修订次数；原确认与旧反馈不代表成员已接受修改后的安排。</text>
      </view>
      <view v-if="canViewFeedback" id="feedback-panel" class="feedback-card">
        <view class="feedback-head"><text>我对 V{{ activePlan.version }} 的反馈</text><text class="feedback-badge">{{ feedbackContextAllowed ? '仅自己可编辑' : '仅供查看' }}</text></view>
        <text class="feedback-note">{{ feedbackContextAllowed ? '每位成员每版保留一条反馈，再次提交会更新自己的记录。发起人提交自身反馈后可查看小队意见。' : '以下保留本版反馈记录，当前阶段仅供查看。' }}</text>
        <text v-if="feedbackError" class="action-error">{{ feedbackError }}</text>
        <text v-if="actionMessage" class="action-message">{{ actionMessage }}</text>
        <text v-if="!feedbackLoaded" class="feedback-note">正在读取你对本版的反馈，请稍候。</text>
        <view v-if="mine" class="saved-feedback">
          <text class="saved-title">已保存：{{ feedbackDecisionText(mine.decision) }}</text>
          <text v-if="mine.node_id" class="feedback-text">关联安排：{{ nodeLabel(mine.node_id) }}</text>
          <text v-if="mine.content" class="feedback-text">{{ mine.content }}</text>
        </view>
        <text v-else-if="feedbackLoaded && !feedbackError" class="feedback-note">你还没有提交本版反馈。</text>
        <template v-if="feedbackLoaded && feedbackContextAllowed">
          <view class="decision-choice">
            <button :class="{ selected: draftDecision === 'accept' }" :disabled="formLocked" @click="chooseDecision('accept')">接受本版行程</button>
            <button :class="{ selected: draftDecision === 'needs_changes' }" :disabled="formLocked" @click="chooseDecision('needs_changes')">需要修改</button>
          </view>
          <text class="field-label">{{ draftDecision === 'needs_changes' ? '具体修改意见（必填）' : '补充说明（选填）' }}</text>
          <textarea class="feedback-input" :value="draftContent" :maxlength="2000" :disabled="formLocked" placeholder="说明你希望如何调整；不要代替其他成员提交意见" auto-height @focus="focusFeedback" @blur="blurFeedback" @input="updateContent($event)" />
          <text class="input-count">{{ draftContent.length }} / 2000</text>
          <text class="field-label">关联安排（选填）</text>
          <picker :range="nodeChoices" range-key="label" :value="selectedNodeIndex" :disabled="formLocked" @change="selectNode($event)"><view class="node-picker">{{ nodeChoices[selectedNodeIndex].label }}<text>⌄</text></view></picker>
          <view v-if="draftStale" class="draft-conflict"><text>你已保存的反馈在其他页面更新。当前输入已保留，请先核对上方保存记录。</text><button :disabled="formLocked" @click="acknowledgeSavedFeedback">已核对记录，保留当前输入</button></view>
          <button class="submit-feedback" :loading="feedbackBusy || pageAction === 'feedback'" :disabled="!canSubmitFeedback" @click="saveFeedback">{{ mine ? '更新我的反馈' : '提交我的反馈' }}</button>
          <button v-if="draftDirty && mine" class="restore-feedback" :disabled="formLocked" @click="restoreFeedback">恢复已保存内容</button>
        </template>
        <text v-else-if="feedbackLoaded" class="feedback-note">{{ feedbackReadOnlyMessage }}</text>
      </view>
      <view v-if="canViewFeedback && isOrganizer" class="feedback-card overview-card">
        <view class="feedback-head"><text>小队对 V{{ activePlan.version }} 的反馈</text><text class="feedback-badge">发起人查看</text></view>
        <text v-if="!mine" class="feedback-note">{{ feedbackContextAllowed ? '请先独立提交自己对本版的反馈，再查看小队意见。' : '本版全员意见仅向已提交本人反馈的发起人开放。' }}</text>
        <template v-else>
          <text v-if="overviewError" class="action-error">{{ overviewError }}</text>
          <template v-if="currentOverview">
            <text class="feedback-note">{{ currentOverview.feedback.length }} 人已反馈 · {{ currentOverview.pending_member_ids.length }} 人尚未反馈</text>
            <view v-for="record in currentOverview.feedback" :key="record.user_id" class="member-feedback">
              <view class="member-feedback-head"><text>{{ memberName(record.user_id) }}</text><text :class="['feedback-result', record.decision]">{{ feedbackDecisionText(record.decision) }}</text></view>
              <text v-if="record.node_id" class="feedback-text">关联安排：{{ nodeLabel(record.node_id) }}</text>
              <text v-if="record.content" class="feedback-text">{{ record.content }}</text>
              <text v-else class="feedback-text">未填写补充说明</text>
            </view>
            <text v-if="currentOverview.pending_member_ids.length" class="pending-feedback">等待：{{ currentOverview.pending_member_ids.map(memberName).join('、') }}</text>
            <text v-if="!hasChangeRequest" class="feedback-note">当前已提交的反馈中没有修改要求。</text>
          </template>
          <text v-else-if="!overviewError" class="feedback-note">正在读取小队反馈…</text>
        </template>
      </view>
      <view v-if="showRevisionStatus" class="feedback-card revision-card">
        <view class="feedback-head"><text>{{ revisionTitle }}</text><text class="feedback-badge">{{ revisionBadge }}</text></view>
        <text class="feedback-note">{{ revisionDescription }}</text>
        <text v-if="revisionError" class="action-error">{{ revisionError }}</text>
        <text v-if="matchingRevisionRun?.error && ['failed', 'cancelled'].includes(matchingRevisionRun.status)" class="action-error">{{ revisionFailureMessage }}</text>
        <view v-if="matchingRevisionRun?.validation_issues.length" class="revision-issues"><text v-for="(issue, index) in matchingRevisionRun.validation_issues" :key="`${issue.code}-${index}`">{{ issue.severity === 'error' ? '需处理：' : '待核实：' }}{{ issue.message }}</text></view>
        <button v-if="pendingRevision && trip?.status !== 'dissolved'" class="recover-revision" :loading="revisionBusy || pageAction === 'recover'" :disabled="revisionBusy || Boolean(pageAction) || Boolean(error)" @click="recoverRevision">确认上次修订提交结果</button>
      </view>
      <button v-if="canOfferRevision" class="revise-button" :loading="revisionBusy || pageAction === 'revision'" :disabled="!canStartRevision" @click="generateRevision">整理共同结论并讨论 V{{ activePlan.version + 1 }}</button>
      <view v-if="canOfferConfirmation" class="feedback-card finalization-card">
        <view class="feedback-head"><text>确定最终行程</text><text class="feedback-badge">发起人操作</text></view>
        <text v-if="confirmationError" class="action-error">{{ confirmationError }}</text>
        <text class="feedback-note">确认后将停止本版的反馈和 AI 修订。行程中的待核实事项仍需自行确认。</text>
        <button v-if="allMembersAccept" class="final-confirm" :loading="confirmationBusy || pageAction === 'confirm'" :disabled="!canActOnConfirmation || draftDirty || Boolean(feedbackError) || Boolean(overviewError)" @click="finalizePlan(false)">确认本版为最终行程</button>
        <text v-else class="feedback-note">{{ mine ? '尚未确认全体成员接受本版行程。可以继续收集反馈，或讨论后由发起人直接锁定。' : '先提交自己的本版反馈，才能查看全员意见并确认是否一致接受；也可讨论后直接锁定。' }}</text>
        <button class="direct-lock" :loading="confirmationBusy || pageAction === 'lock'" :disabled="!canActOnConfirmation" @click="finalizePlan(true)">直接锁定本版行程</button>
        <text v-if="draftDirty" class="feedback-note">当前反馈输入尚未提交。请先保存或恢复已保存内容；直接锁定不会替你保存这些输入。</text>
        <text class="feedback-note">直接锁定会单独记录确认方式与是否全员一致，不会把未反馈或修改意见改成接受。</text>
      </view>
      <view v-if="activePlan.version >= 3 && canViewFeedback" class="version-limit">AI 版本最多到 V3。仍有修改意见时，请由发起人组织协商；本页不会生成 V4。</view>
    </template>
    <view v-if="confirmationWarningPreview" class="warning-review-overlay">
      <view class="warning-review-panel">
        <text class="warning-review-title">确认前请核对待核实事项</text>
        <text class="warning-review-note">以下是当前行程的全部提醒。接受提醒不会将尚未核实的信息变为已验证。</text>
        <text v-if="confirmationWarningPreview.cost_status === 'unverified'" class="warning-review-note">费用信息不完整，尚不能判断整趟行程是否符合预算。</text>
        <scroll-view class="warning-review-list" scroll-y>
          <text v-for="(warning, index) in confirmationWarningPreview.warnings" :key="index" class="warning-review-item">{{ index + 1 }}. {{ warning }}</text>
        </scroll-view>
        <button class="accept-confirmation-warnings" @click="answerWarningReview(true)">接受提醒并继续</button>
        <button class="cancel-confirmation-warnings" @click="answerWarningReview(false)">取消确认</button>
      </view>
    </view>
  </view>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { onHide, onLoad, onShow, onUnload } from '@dcloudio/uni-app'
import { ApiError } from '../../services/api-error'
import { ensureLogin } from '../../services/modules/auth'
import { planApi } from '../../services/modules/plans'
import { tripApi } from '../../services/modules/trips'
import { decisionApi } from '../../services/modules/decisions'
import { canEditConfirmedPlan, getPlanStage } from '../../services/planning-status'
import { useFeedback } from '../../composables/useFeedback'
import { useRevisionRun } from '../../composables/useRevisionRun'
import { usePlanConfirmation } from '../../composables/usePlanConfirmation'
import { usePlanWarnings } from '../../composables/usePlanWarnings'
import { validateVersionOverview, getSelectedVersionEntry, getConfirmationSummary, savedFeedbackNodeLabel } from '../../services/plan-history'
import type { FeedbackNodeAnchor, Plan, TravelMode } from '../../types/plan'
import { isUnverifiedLocation, nodeCostText } from '../../services/plan-cost'
import type { Trip } from '../../types/trip'
import type { FeedbackDecision } from '../../types/feedback'
import type { ConfirmationPreview, RunRequest, VersionOverview } from '../../types/business'

const travelModeLabels: Record<TravelMode, string> = { walking: '步行', transit: '公交地铁', driving: '驾车（打车参考）' }

const activePlan = ref<Plan | null>(null)
const currentPlan = ref<Plan | null>(null)
const currentManualRevision = ref(0)
const versionOverview = ref<VersionOverview | null>(null)
const selectedVersion = ref<number | null>(null)
const activeDay = ref(1)
const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const tripId = ref('')
const trip = ref<Trip | null>(null)
const currentUserId = ref('')
const { warningGroups, expandedWarningGroups, toggleWarningGroup } = usePlanWarnings(activePlan, tripId, currentUserId, selectedVersion)
const manualRevision = ref(0)
const originalFeedbackNodes = ref<FeedbackNodeAnchor[] | null>(null)
const pageAction = ref('')
const actionMessage = ref('')
const confirmationWarningPreview = ref<ConfirmationPreview | null>(null)
let warningReviewAnswer: ((accepted: boolean) => void) | null = null
const draftDecision = ref<FeedbackDecision | ''>('')
const draftContent = ref('')
const feedbackFocused = ref(false)
const draftNodeId = ref('')
const draftDirty = ref(false)
const draftSavedAt = ref('')
let refreshTimer: ReturnType<typeof setInterval> | null = null
let visible = false
let lifecycle = 0
let viewRevision = 0
let planLoad: { epoch: number; view: number; promise: Promise<boolean> } | null = null
let revisionSessionActive = false
let discussionRequest: { planId: string; command: RunRequest } | null = null
const myMember = computed(() => trip.value?.members.find((member) => member.id === currentUserId.value))
const isOrganizer = computed(() => Boolean(myMember.value && trip.value?.organizer_id === currentUserId.value))
const {
  mine, overview, loaded: feedbackLoaded, refreshing: feedbackRefreshing,
  busy: feedbackBusy, error: feedbackError, overviewError,
  resume: resumeFeedback, submit: submitMemberFeedback, pause: pauseFeedback,
} = useFeedback(tripId, currentUserId, activePlan, isOrganizer)
const {
  run: revisionRun, pendingRequest: pendingRevision, busy: revisionBusy,
  refreshing: revisionRefreshing, error: revisionError, isActive: revisionActive,
  resume: resumeRevision, refresh: refreshRevision, start: startRevision, pause: pauseRevision,
} = useRevisionRun(tripId, currentUserId)
const {
  busy: confirmationBusy, error: confirmationError,
  resume: resumeConfirmation, pause: pauseConfirmation, confirm: confirmCurrentPlan,
} = usePlanConfirmation(tripId, currentUserId, currentPlan, currentManualRevision)
const latestVersionEntry = computed(() => versionOverview.value ? getSelectedVersionEntry(versionOverview.value, null) : null)
const isViewingCurrent = computed(() => selectedVersion.value === null && Boolean(activePlan.value && currentPlan.value
  && activePlan.value.id === currentPlan.value.id && activePlan.value.version === currentPlan.value.version
  && (tripId.value === 'demo-trip' || latestVersionEntry.value?.plan_id === activePlan.value.id)))
const displayedConfirmation = computed(() => versionOverview.value && activePlan.value
  ? getConfirmationSummary(versionOverview.value, activePlan.value.id) : null)
const versionSwitchLocked = computed(() => Boolean(pageAction.value) || feedbackBusy.value || revisionBusy.value || confirmationBusy.value)
const currentDay = computed(() => activePlan.value?.days.find((day) => day.day === activeDay.value))
const paceText = computed(() => ({ relaxed: '轻松', balanced: '适中', packed: '紧凑' }[activePlan.value?.pace || 'balanced']))
const stage = computed(() => trip.value ? getPlanStage(trip.value.status, Boolean(activePlan.value)) : null)
const canViewFeedback = computed(() => isViewingCurrent.value && Boolean(activePlan.value && trip.value && myMember.value && tripId.value !== 'demo-trip'))
const tripOpen = computed(() => {
  if (!trip.value || trip.value.status === 'dissolved') return false
  const end = Date.parse(`${trip.value.end_date || trip.value.start_date}T${trip.value.end_time || '23:59'}:00`)
  return !Number.isFinite(end) || end >= Date.now()
})
const canOfferManualEdit = computed(() => canEditConfirmedPlan(trip.value, currentUserId.value, {
  plan: activePlan.value, currentPlan: currentPlan.value, versions: versionOverview.value,
  currentManualRevision: currentManualRevision.value, displayedManualRevision: manualRevision.value,
  historical: selectedVersion.value !== null, readReady: !loading.value && !error.value,
}))
const feedbackContextAllowed = computed(() => canViewFeedback.value && tripOpen.value
  && ['reviewing', 'manual_resolution', 'awaiting_decision'].includes(trip.value?.status || '')
  && trip.value?.current_version === activePlan.value?.version)
const feedbackEditable = computed(() => feedbackContextAllowed.value && feedbackLoaded.value
  && !error.value && !feedbackBusy.value
  && !revisionActive.value && !pendingRevision.value && !revisionBusy.value && !confirmationBusy.value)
const feedbackAllowed = computed(() => feedbackEditable.value
  && !refreshing.value && !feedbackRefreshing.value && !revisionRefreshing.value)
// Background reads must not disable a focused textarea and interrupt its IME.
const formLocked = computed(() => !feedbackEditable.value || Boolean(pageAction.value))
const draftStale = computed(() => draftDirty.value && draftSavedAt.value !== (mine.value?.updated_at || ''))
const canSubmitFeedback = computed(() => !formLocked.value && feedbackAllowed.value && !draftStale.value && Boolean(draftDecision.value)
  && draftContent.value.trim().length <= 2000
  && (draftDecision.value !== 'needs_changes' || Boolean(draftContent.value.trim()))
  && (!draftNodeId.value || nodeChoices.value.some((item) => item.id === draftNodeId.value)))
const nodeChoices = computed(() => [{ id: '', label: '整份行程（不关联单个安排）' }, ...(activePlan.value?.days.flatMap((day) =>
  day.nodes.map((node) => ({ id: node.id, label: `Day ${day.day} · ${node.start_time} ${node.title}` }))) || [])])
const selectedNodeIndex = computed(() => Math.max(0, nodeChoices.value.findIndex((item) => item.id === draftNodeId.value)))
const currentOverview = computed(() => overview.value?.version === activePlan.value?.version ? overview.value : null)
const hasChangeRequest = computed(() => currentOverview.value?.feedback.some((record) => record.decision === 'needs_changes') || false)
const canOfferRevision = computed(() => isOrganizer.value && feedbackContextAllowed.value && trip.value?.status === 'reviewing'
  && (activePlan.value?.version === 1 || activePlan.value?.version === 2) && Boolean(mine.value)
  && Boolean(currentOverview.value) && hasChangeRequest.value && !error.value && !feedbackError.value && !overviewError.value
  && !revisionActive.value && !pendingRevision.value)
const canStartRevision = computed(() => canOfferRevision.value && !pageAction.value && !refreshing.value
  && !feedbackRefreshing.value && !feedbackBusy.value && !revisionBusy.value && !revisionRefreshing.value && !confirmationBusy.value)
const allMembersAccept = computed(() => Boolean(currentOverview.value && activePlan.value && trip.value
  && currentOverview.value.pending_member_ids.length === 0 && currentOverview.value.feedback.length === trip.value.members.length
  && trip.value.members.every((member) => currentOverview.value!.feedback.some((record) => record.user_id === member.id
    && record.plan_id === activePlan.value!.id && record.version === activePlan.value!.version && record.decision === 'accept'))))
const canOfferConfirmation = computed(() => canViewFeedback.value && isOrganizer.value && tripOpen.value
  && ['reviewing', 'manual_resolution', 'awaiting_decision'].includes(trip.value?.status || '') && Boolean(versionOverview.value)
  && !versionOverview.value?.confirmation && !error.value && !revisionActive.value && !pendingRevision.value)
const canActOnConfirmation = computed(() => canOfferConfirmation.value && !pageAction.value && !refreshing.value
  && !feedbackBusy.value && !feedbackRefreshing.value && !revisionBusy.value && !revisionRefreshing.value && !confirmationBusy.value)
const matchingRevisionRun = computed(() => revisionRun.value && activePlan.value
  && revisionRun.value.target_version === activePlan.value.version + 1 ? revisionRun.value : null)
const failedRevision = computed(() => Boolean(matchingRevisionRun.value && ['failed', 'cancelled'].includes(matchingRevisionRun.value.status)))
const showRevisionStatus = computed(() => canViewFeedback.value && isOrganizer.value && !['confirmed', 'dissolved'].includes(trip.value?.status || '')
  && Boolean(pendingRevision.value || matchingRevisionRun.value || revisionError.value || revisionActive.value))
const revisionFailureMessage = computed(() => matchingRevisionRun.value?.error?.replace('请使用新的 request_id 重试', '请重新发起修订') || '')
const revisionTitle = computed(() => pendingRevision.value ? '正在确认上次修订提交'
  : failedRevision.value ? '本次修订未完成' : matchingRevisionRun.value?.status === 'completed' ? '新版本已生成，正在更新行程' : '正在生成新版本')
const revisionBadge = computed(() => pendingRevision.value ? '待确认' : failedRevision.value ? '未完成'
  : matchingRevisionRun.value?.status === 'completed' ? '已完成' : '处理中')
const revisionDescription = computed(() => pendingRevision.value
  ? '暂未确认服务器是否受理。请恢复同一次提交，避免重复创建修订任务。'
  : failedRevision.value ? '本次任务没有发布新版本，下方保留原行程。核对原因后可以重新发起。'
    : matchingRevisionRun.value?.status === 'completed' ? '修订任务已完成，页面正在读取已发布的新行程；也可以点击重新读取。'
    : '新版本发布后会自动显示；生成期间保留原行程，暂不接收本版的新反馈。')
const feedbackReadOnlyMessage = computed(() => !tripOpen.value ? '本次旅行已结束或解散，反馈仅供查看。'
  : trip.value?.status === 'revising' || revisionActive.value || pendingRevision.value ? '正在处理修订任务，本版反馈暂时只读。'
    : trip.value?.status === 'confirmed' ? '行程已确认，本版反馈仅供查看。'
      : '当前阶段暂不接收新的反馈，请刷新行程后查看。')

function clearDraft() {
  feedbackFocused.value = false
  draftDecision.value = ''; draftContent.value = ''; draftNodeId.value = ''; draftDirty.value = false; draftSavedAt.value = ''
}
function restoreFeedback() {
  draftDecision.value = mine.value?.decision || ''
  draftContent.value = mine.value?.content || ''
  draftNodeId.value = mine.value?.node_id || ''
  draftSavedAt.value = mine.value?.updated_at || ''
  draftDirty.value = false
}
watch(() => JSON.stringify([tripId.value, currentUserId.value, activePlan.value?.id, activePlan.value?.version]), () => {
  clearDraft(); actionMessage.value = ''
}, { flush: 'sync' })
watch(mine, () => { if (!draftDirty.value && !feedbackFocused.value) restoreFeedback() }, { flush: 'sync' })
watch([tripId, currentUserId], () => { pauseRevision(); revisionSessionActive = false }, { flush: 'sync' })

function touchDraft() {
  // While focused, mine may have advanced without replacing the displayed text.
  if (!draftDirty.value && !feedbackFocused.value) draftSavedAt.value = mine.value?.updated_at || ''
  draftDirty.value = true
  actionMessage.value = ''
}
function chooseDecision(value: FeedbackDecision) { if (!formLocked.value) { touchDraft(); draftDecision.value = value } }
function eventValue(event: unknown): unknown {
  return event && typeof event === 'object' && 'detail' in event && event.detail && typeof event.detail === 'object'
    && 'value' in event.detail ? event.detail.value : undefined
}
function updateContent(event: unknown) {
  const value = eventValue(event)
  if (!formLocked.value && typeof value === 'string') { touchDraft(); draftContent.value = value }
}
function focusFeedback() { feedbackFocused.value = true }
function blurFeedback(event: unknown) {
  // WeChat's blur event carries the final text, including a just-committed IME value.
  const value = eventValue(event)
  if (typeof value === 'string' && value !== draftContent.value) updateContent(event)
  feedbackFocused.value = false
  if (!draftDirty.value) restoreFeedback()
}
function selectNode(event: unknown) {
  const value = Number(eventValue(event))
  if (formLocked.value || !Number.isInteger(value) || !nodeChoices.value[value]) return
  touchDraft(); draftNodeId.value = nodeChoices.value[value].id
}
function commentOnNode(id: string) {
  if (formLocked.value || !nodeChoices.value.some((item) => item.id === id)) return
  touchDraft(); draftDecision.value = 'needs_changes'; draftNodeId.value = id
  uni.pageScrollTo({ selector: '#feedback-panel', duration: 250 })
}
function acknowledgeSavedFeedback() { if (!formLocked.value) { draftSavedAt.value = mine.value?.updated_at || ''; actionMessage.value = '' } }
function feedbackDecisionText(decision: FeedbackDecision) { return decision === 'accept' ? '接受' : '需要修改' }
function nodeLabel(id: string) { return savedFeedbackNodeLabel(id, manualRevision.value, originalFeedbackNodes.value, nodeChoices.value) }
function memberName(id: string) { return trip.value?.members.find((member) => member.id === id)?.nickname || '旅行成员' }
function isCurrent(epoch: number, requestedTrip: string, requestedUser?: string) {
  return visible && epoch === lifecycle && tripId.value === requestedTrip
    && (requestedUser === undefined || currentUserId.value === requestedUser)
}

function formatConfirmationTime(value: string) {
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return value
  const pad = (part: number) => String(part).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

async function selectVersion(version: number | null) {
  if (!visible || versionSwitchLocked.value || version === selectedVersion.value) return
  if (version !== null && (!versionOverview.value || !getSelectedVersionEntry(versionOverview.value, version))) return
  const epoch = lifecycle, requestedTrip = tripId.value, requestedUser = currentUserId.value
  pageAction.value = 'version'
  try {
    if (draftDirty.value && !await confirmAction('切换行程版本？', '当前尚未提交的反馈输入将被清空，已保存的反馈仍会保留。', '切换版本')) return
    if (!isCurrent(epoch, requestedTrip, requestedUser)) return
    selectedVersion.value = version
    viewRevision += 1
    activePlan.value = null
    manualRevision.value = 0
    originalFeedbackNodes.value = null
    clearDraft(); actionMessage.value = ''; error.value = ''
    pauseFeedback(); pauseRevision(); pauseConfirmation(); revisionSessionActive = false
    await refreshPlan(true)
  } finally { if (isCurrent(epoch, requestedTrip, requestedUser)) pageAction.value = '' }
}

function openRoom() {
  if (!tripId.value) {
    uni.switchTab({ url: '/pages/travel/travel' })
    return
  }
  uni.setStorageSync('currentTripId', tripId.value)
  const pages = getCurrentPages() as Array<{ route?: string; options?: Record<string, string> }>
  const previous = pages[pages.length - 2]
  if (previous?.route === 'pages/room/room' && previous.options?.tripId === tripId.value) {
    uni.navigateBack()
  } else {
    uni.redirectTo({ url: `/pages/room/room?tripId=${encodeURIComponent(tripId.value)}` })
  }
}

async function openManualEdit() {
  if (!canOfferManualEdit.value || versionSwitchLocked.value || refreshing.value || !currentPlan.value) return
  const epoch = lifecycle, requestedTrip = tripId.value, requestedUser = currentUserId.value
  const shownPlan = currentPlan.value.id, shownVersion = currentPlan.value.version, shownRevision = currentManualRevision.value
  pageAction.value = 'manual-edit'; actionMessage.value = ''
  try {
    if (!await refreshPlan() || !isCurrent(epoch, requestedTrip, requestedUser)) return
    if (!canOfferManualEdit.value || currentPlan.value?.id !== shownPlan || currentPlan.value.version !== shownVersion
      || currentManualRevision.value !== shownRevision) {
      actionMessage.value = '行程已变化，请核对最新内容后再进入编辑。'
      return
    }
    uni.navigateTo({ url: `/pages/plan-edit/plan-edit?tripId=${encodeURIComponent(requestedTrip)}` })
  } finally { if (isCurrent(epoch, requestedTrip, requestedUser)) pageAction.value = '' }
}

async function fetchPlan(showLoading: boolean, epoch: number): Promise<boolean> {
  if (!visible || epoch !== lifecycle) return false
  if (!tripId.value) {
    error.value = '未选择旅行，请返回旅行列表后重新进入。'
    loading.value = false
    return false
  }
  const requestedTripId = tripId.value
  const requestedView = viewRevision
  const requestedVersion = selectedVersion.value
  const stillCurrent = () => isCurrent(epoch, requestedTripId) && viewRevision === requestedView
  refreshing.value = true
  if (showLoading && !activePlan.value) loading.value = true
  try {
    const user = await ensureLogin()
    if (!stillCurrent()) return false
    currentUserId.value = user.id
    const latestTrip = await tripApi.get(requestedTripId)
    if (!stillCurrent()) return false
    trip.value = latestTrip
    const [versionsResult, currentResult] = await Promise.allSettled([
      requestedTripId === 'demo-trip' ? Promise.resolve(null) : planApi.listVersions(requestedTripId),
      planApi.getCurrent(requestedTripId),
    ])
    if (!stillCurrent()) return false
    if (versionsResult.status === 'rejected') throw versionsResult.reason
    const versions = versionsResult.value
    if (versions !== null && !validateVersionOverview(versions)) throw new Error('行程版本列表不完整，请重新读取。')
    versionOverview.value = versions
    let latest = null
    if (currentResult.status === 'fulfilled') {
      latest = currentResult.value
      if (latest.trip_id !== requestedTripId || latest.plan.trip_id !== requestedTripId || latest.plan.version !== latest.version) throw new Error('行程响应与当前旅行不匹配，请重新读取。')
      const latestEntry = versions ? getSelectedVersionEntry(versions, null) : null
      if (versions && (!latestEntry || latestEntry.plan_id !== latest.plan.id || latestEntry.version !== latest.version
        || versions.manual_revision !== latest.manual_revision)) throw new Error('行程版本正在更新，请重新读取后再操作。')
    } else {
      const readError = currentResult.reason
      if (!(readError instanceof ApiError && readError.statusCode === 404 && (!readError.code || readError.code === 'plan_not_found'))) throw readError
      if (versions?.versions.length) throw new Error('已发布版本暂未读取到内容，请重新读取。')
    }
    currentPlan.value = latest?.plan || null
    currentManualRevision.value = latest?.manual_revision || 0
    let displayed = latest
    if (requestedVersion !== null) {
      const selected = versions ? getSelectedVersionEntry(versions, requestedVersion) : null
      if (!selected) throw new Error('所选历史版本不存在，请返回当前版本后重新选择。')
      displayed = await planApi.getVersion(requestedTripId, requestedVersion)
      if (!stillCurrent()) return false
      if (displayed.trip_id !== requestedTripId || displayed.plan.trip_id !== requestedTripId
        || displayed.version !== requestedVersion || displayed.plan.version !== requestedVersion || displayed.plan.id !== selected.plan_id) {
        throw new Error('历史行程响应与所选版本不匹配，请重新读取。')
      }
    }
    activePlan.value = displayed?.plan || null
    manualRevision.value = displayed?.manual_revision || 0
    originalFeedbackNodes.value = displayed?.original_feedback_nodes || null
    if (activePlan.value && !activePlan.value.days.some((day) => day.day === activeDay.value)) activeDay.value = activePlan.value.days[0]?.day || 1
    if (canViewFeedback.value) await resumeFeedback({ currentPlanVerified: true })
    else pauseFeedback()
    if (!stillCurrent()) return false
    if (isViewingCurrent.value && isOrganizer.value && tripId.value !== 'demo-trip' && !['dissolved', 'confirmed'].includes(trip.value?.status || '')) {
      if (revisionSessionActive) await refreshRevision()
      else { revisionSessionActive = true; await resumeRevision() }
    } else { pauseRevision(); revisionSessionActive = false }
    if (!stillCurrent()) return false
    if (isViewingCurrent.value && isOrganizer.value && tripOpen.value && ['reviewing', 'manual_resolution', 'awaiting_decision'].includes(trip.value?.status || '')) await resumeConfirmation()
    else pauseConfirmation()
    if (!stillCurrent()) return false
    error.value = ''
    return true
  } catch (readError) {
    if (!stillCurrent()) return false
    pauseFeedback(); pauseRevision(); pauseConfirmation(); revisionSessionActive = false
    if (requestedVersion !== null) { activePlan.value = null; manualRevision.value = 0; originalFeedbackNodes.value = null }
    if (readError instanceof ApiError && [401, 403, 404].includes(readError.statusCode || 0)) {
      trip.value = null
      activePlan.value = null
      currentPlan.value = null
      versionOverview.value = null
      currentManualRevision.value = 0
      manualRevision.value = 0
      originalFeedbackNodes.value = null
      if (readError.statusCode === 401) currentUserId.value = ''
    }
    error.value = readError instanceof Error ? readError.message : '读取行程失败，请稍后重试。'
    return false
  } finally {
    if (stillCurrent()) {
      loading.value = false
      refreshing.value = false
    }
  }
}

async function refreshPlan(showLoading = false): Promise<boolean> {
  const epoch = lifecycle
  const view = viewRevision
  if (planLoad?.epoch === epoch && planLoad.view === view) return planLoad.promise
  const entry = { epoch, view, promise: fetchPlan(showLoading, epoch) }
  planLoad = entry
  try { return await entry.promise }
  finally { if (planLoad === entry) planLoad = null }
}

async function saveFeedback() {
  if (!canSubmitFeedback.value || !activePlan.value) return
  const epoch = lifecycle, requestedTrip = tripId.value, requestedUser = currentUserId.value
  const shownPlan = activePlan.value.id, shownVersion = activePlan.value.version
  const payload = { plan_id: shownPlan, decision: draftDecision.value as FeedbackDecision,
    content: draftContent.value.trim() || null, node_id: draftNodeId.value || null }
  pageAction.value = 'feedback'; actionMessage.value = ''
  try {
    if (!await refreshPlan() || !isCurrent(epoch, requestedTrip, requestedUser)) return
    if (activePlan.value?.id !== shownPlan || activePlan.value.version !== shownVersion) {
      actionMessage.value = '行程已发布新版本，本次旧版反馈未提交。请查看新行程后重新填写。'; return
    }
    if (!feedbackAllowed.value || draftStale.value) {
      actionMessage.value = draftStale.value ? '已保存记录发生变化，请先核对后再提交。' : '当前阶段暂不接收反馈，请核对最新行程状态。'; return
    }
    if (payload.node_id && !nodeChoices.value.some((item) => item.id === payload.node_id)) {
      actionMessage.value = '关联安排已变化，请重新选择。'; return
    }
    const saved = await submitMemberFeedback(payload)
    if (!isCurrent(epoch, requestedTrip, requestedUser)) return
    if (saved) { restoreFeedback(); actionMessage.value = `已保存你对 V${shownVersion} 的反馈。` }
    else actionMessage.value = feedbackError.value || '本次提交尚未确认保存，请核对已保存内容后再重试。'
    await refreshPlan()
  } finally { if (isCurrent(epoch, requestedTrip, requestedUser)) pageAction.value = '' }
}

function confirmAction(title: string, content: string, confirmText: string) {
  return new Promise<boolean>((resolve) => uni.showModal({ title, content, confirmText,
    success: (result) => resolve(result.confirm), fail: () => resolve(false) }))
}
async function generateRevision() {
  if (!canStartRevision.value || !activePlan.value) return
  const epoch = lifecycle, requestedTrip = tripId.value, requestedUser = currentUserId.value
  const shownPlan = activePlan.value.id, version = activePlan.value.version
  const unchanged = () => activePlan.value?.id === shownPlan && activePlan.value.version === version
  pageAction.value = 'revision'; actionMessage.value = ''
  try {
    if (!await refreshPlan() || !isCurrent(epoch, requestedTrip, requestedUser)) return
    if (!unchanged() || !canOfferRevision.value) { actionMessage.value = '行程或反馈状态已变化，请核对后再生成。'; return }
    const missing = currentOverview.value?.pending_member_ids || []
    if (missing.length && !await confirmAction(`还有 ${missing.length} 名成员未反馈`, '确认先根据已提交的反馈整理小队共同结论吗？生成新版本前仍需确认结论。', '继续讨论')) return
    if (!isCurrent(epoch, requestedTrip, requestedUser)) return
    if (!await refreshPlan() || !isCurrent(epoch, requestedTrip, requestedUser)) return
    if (!unchanged() || !canOfferRevision.value) { actionMessage.value = '行程或反馈状态已变化，本次没有发起修订。'; return }
    const latestMissing = currentOverview.value?.pending_member_ids || []
    if (latestMissing.some((id) => !missing.includes(id))) { actionMessage.value = '未反馈成员发生变化，请重新核对后再生成。'; return }
    if (discussionRequest?.planId !== shownPlan) discussionRequest = {
      planId: shownPlan, command: {
        request_id: `discussion-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`,
        expected_version: version, force: latestMissing.length > 0,
      },
    }
    const decision = await decisionApi.startRevisionDiscussion(requestedTrip, discussionRequest.command)
    if (!isCurrent(epoch, requestedTrip, requestedUser)) return
    if (decision.kind !== 'revision' || decision.target_version !== version + 1) throw new Error('讨论与当前行程版本不匹配，请重新读取。')
    discussionRequest = null
    openRoom()
  } catch (failure) {
    if (failure instanceof ApiError && failure.statusCode && failure.statusCode >= 400
      && failure.statusCode < 500 && failure.statusCode !== 408) discussionRequest = null
    if (isCurrent(epoch, requestedTrip, requestedUser)) actionMessage.value = failure instanceof Error ? failure.message : '暂时无法开始讨论，请重新读取后重试。'
  } finally { if (isCurrent(epoch, requestedTrip, requestedUser)) pageAction.value = '' }
}
async function recoverRevision() {
  if (!visible || !isViewingCurrent.value || !isOrganizer.value || ['confirmed', 'dissolved'].includes(trip.value?.status || '') || !pendingRevision.value || pageAction.value || revisionBusy.value || confirmationBusy.value || error.value) return
  const epoch = lifecycle, requestedTrip = tripId.value, requestedUser = currentUserId.value
  pageAction.value = 'recover'; actionMessage.value = ''
  try {
    if (!await refreshPlan() || !isCurrent(epoch, requestedTrip, requestedUser) || !isOrganizer.value) return
    await resumeRevision()
    if (isCurrent(epoch, requestedTrip, requestedUser)) await refreshPlan()
  } finally { if (isCurrent(epoch, requestedTrip, requestedUser)) pageAction.value = '' }
}

function confirmationFeedbackKey() {
  return JSON.stringify({
    members: trip.value?.members.map((member) => member.id).sort(),
    mine: mine.value ? [mine.value.version, mine.value.decision, mine.value.updated_at] : null,
    feedback: currentOverview.value?.feedback.map((record) => [record.user_id, record.decision, record.content, record.node_id, record.updated_at])
      .sort((left, right) => String(left[0]).localeCompare(String(right[0]))),
    pending: currentOverview.value?.pending_member_ids.slice().sort(),
  })
}

function answerWarningReview(accepted: boolean) {
  const answer = warningReviewAnswer
  warningReviewAnswer = null
  confirmationWarningPreview.value = null
  answer?.(accepted)
}

function reviewConfirmationWarnings(preview: ConfirmationPreview): Promise<boolean> {
  answerWarningReview(false)
  confirmationWarningPreview.value = preview
  return new Promise(resolve => { warningReviewAnswer = resolve })
}

watch([tripId, currentUserId, currentManualRevision, () => currentPlan.value?.id,
  () => trip.value?.status, () => trip.value?.organizer_id], () => answerWarningReview(false), { flush: 'sync' })

async function finalizePlan(directLock: boolean) {
  if (!canActOnConfirmation.value || !activePlan.value || !currentPlan.value) return
  if (!directLock && (draftDirty.value || !allMembersAccept.value || feedbackError.value || overviewError.value)) return
  const epoch = lifecycle, requestedTrip = tripId.value, requestedUser = currentUserId.value
  const shownPlanId = activePlan.value.id, shownVersion = activePlan.value.version, shownRevision = currentManualRevision.value
  const unchanged = () => isViewingCurrent.value && activePlan.value?.id === shownPlanId
    && activePlan.value.version === shownVersion && currentManualRevision.value === shownRevision
  pageAction.value = directLock ? 'lock' : 'confirm'; actionMessage.value = ''
  try {
    if (!await refreshPlan() || !isCurrent(epoch, requestedTrip, requestedUser)) return
    if (!unchanged() || !canOfferConfirmation.value || !directLock && !allMembersAccept.value) {
      actionMessage.value = '行程或成员反馈状态已变化，请核对最新内容后再确认。'; return
    }
    const feedbackKey = confirmationFeedbackKey()
    const pending = currentOverview.value?.pending_member_ids.length
    const changes = currentOverview.value?.feedback.filter((record) => record.decision === 'needs_changes').length
    const context = currentOverview.value ? `本版有 ${pending || 0} 人尚未反馈，${changes || 0} 人提出修改。` : '当前尚未核实全员接受本版行程。'
    const approved = await confirmAction(directLock ? `直接锁定 V${shownVersion}？` : `确认 V${shownVersion} 为最终行程？`, directLock
      ? `${context} ${draftDirty.value ? '当前未提交的反馈输入不会被保存。' : ''}直接锁定后将停止本版反馈与 AI 修订，并记录“发起人直接锁定”及是否全员一致。请在小队讨论后明确确认。`
      : '全体成员目前已接受本版行程。确认后将停止本版反馈与 AI 修订，请核对行程与待核实提醒。', directLock ? '确认锁定' : '确认行程')
    if (!approved || !isCurrent(epoch, requestedTrip, requestedUser)) return
    if (!await refreshPlan() || !isCurrent(epoch, requestedTrip, requestedUser)) return
    if (!unchanged() || !canOfferConfirmation.value || feedbackKey !== confirmationFeedbackKey() || !directLock && !allMembersAccept.value) {
      actionMessage.value = '行程、人工修订或成员反馈已更新，本次确认未提交。请重新核对最新内容。'; return
    }
    let warningReviewCancelled = false
    const record = await confirmCurrentPlan(directLock, directLock, async preview => {
      if (!isCurrent(epoch, requestedTrip, requestedUser) || !unchanged()) return false
      const accepted = await reviewConfirmationWarnings(preview)
      warningReviewCancelled = !accepted
      return accepted && isCurrent(epoch, requestedTrip, requestedUser) && unchanged()
    })
    if (!isCurrent(epoch, requestedTrip, requestedUser)) return
    if (record) restoreFeedback()
    actionMessage.value = record ? directLock ? '已由发起人直接锁定本版行程。' : '已确认本版为最终行程。'
      : warningReviewCancelled ? '已取消本次确认，没有提交。'
        : confirmationError.value || '本次确认尚未核实，请重新读取确认记录后再操作。'
    await refreshPlan()
  } finally {
    answerWarningReview(false)
    if (isCurrent(epoch, requestedTrip, requestedUser)) pageAction.value = ''
  }
}
watch(() => revisionRun.value?.status, (status, previous) => {
  if (visible && status && status !== previous && ['completed', 'failed', 'cancelled'].includes(status)) void refreshPlan()
})

function stopRefreshing() {
  answerWarningReview(false)
  visible = false
  feedbackFocused.value = false
  lifecycle += 1
  pauseFeedback(); pauseRevision(); pauseConfirmation(); revisionSessionActive = false
  if (refreshTimer) clearInterval(refreshTimer)
  refreshTimer = null
  refreshing.value = false
  pageAction.value = ''
}

onLoad((options) => {
  tripId.value = String(options?.tripId || uni.getStorageSync('currentTripId') || '')
})
onShow(() => {
  stopRefreshing()
  visible = true
  void refreshPlan(true)
  refreshTimer = setInterval(() => {
    if (!feedbackFocused.value && !pageAction.value) void refreshPlan()
  }, 5000)
})
onHide(stopRefreshing)
onUnload(stopRefreshing)
</script>

<style scoped>
.warning-toggle { margin: 12rpx 0; padding: 0 20rpx; width: fit-content; font-size: 23rpx; color: #695021; background: #f0e6cb; border-radius: 14rpx; }
.warning-detail { display: block; margin-top: 14rpx; line-height: 1.7; }
.travel-options { margin-top: 18rpx; padding: 18rpx; background: #f2f7ef; border-radius: 18rpx; }
.route-list { margin: 24rpx 0; }
.travel-heading, .route-title, .travel-option { display: block; }
.travel-heading { color: #214b35; font-size: 27rpx; font-weight: 750; }
.route-title { font-size: 24rpx; color: #243a2d; font-weight: 650; }
.travel-option { margin-top: 7rpx; font-size: 22rpx; color: #4e6155; line-height: 1.5; }
.route-group { margin-top: 20rpx; padding-top: 15rpx; border-top: 1rpx solid #dbe7d7; }
.route-selected { font-weight: 750; color: #246047; }

.warning-review-overlay{position:fixed;inset:0;z-index:1000;display:flex;align-items:center;justify-content:center;padding:28rpx;background:rgba(15,34,23,.5)}.warning-review-panel{box-sizing:border-box;width:100%;max-width:680rpx;max-height:88vh;padding:30rpx;border-radius:32rpx;background:#fffdf6}.warning-review-title{display:block;font-size:29rpx;font-weight:800;color:#695021}.warning-review-note{display:block;margin-top:14rpx;font-size:23rpx;line-height:1.65;color:#766b54}.warning-review-list{height:42vh;margin:22rpx 0;background:#fff4db;border-radius:18rpx}.warning-review-item{display:block;padding:18rpx 20rpx;font-size:23rpx;line-height:1.7;word-break:break-word;color:#715b31}.accept-confirmation-warnings,.cancel-confirmation-warnings{margin-top:16rpx;border-radius:20rpx;font-size:25rpx}.accept-confirmation-warnings{background:#37945a;color:white}.cancel-confirmation-warnings{background:#eaf0e4;color:#50644b}
.manual-edit{width:100%;min-height:78rpx;display:flex;align-items:center;justify-content:center;margin:22rpx 0 0;padding:18rpx 22rpx;border-radius:24rpx;font-size:24rpx;line-height:1.5;background:#20352a;color:white}.manual-edit[disabled]{opacity:.5}
.version-card{margin-bottom:22rpx;padding:24rpx;border-radius:28rpx;background:white;box-shadow:0 10rpx 28rpx rgba(48,93,61,.06)}.version-card .feedback-head>text:first-child{font-size:25rpx}.version-tabs{display:flex;flex-wrap:wrap;gap:12rpx;margin-top:18rpx}.version-tabs button{margin:0;padding:14rpx 22rpx;border-radius:18rpx;background:#edf3e9;color:#5e7863;font-size:22rpx;line-height:1.5}.version-tabs button.selected{background:#3a965e;color:white;font-weight:800}.version-tabs button[disabled],.history-banner button[disabled],.finalization-card button[disabled]{opacity:.5}.history-banner{margin-bottom:22rpx;padding:26rpx;border-radius:28rpx;background:#fff2dc}.history-banner>text{display:block;font-size:23rpx;line-height:1.65;color:#8c6c38}.history-banner>text:first-child{font-weight:800;font-size:27rpx}.history-banner>text+text{margin-top:10rpx}.history-banner button,.final-confirm,.direct-lock{width:100%;min-height:76rpx;display:flex;align-items:center;justify-content:center;margin:20rpx 0 0;padding:16rpx 22rpx;border-radius:22rpx;background:#20352a;color:white;line-height:1.5;font-size:24rpx}.confirmation-record{background:#eaf5e5}.confirmation-record .feedback-badge{white-space:normal;text-align:center;max-width:190rpx}.confirmation-caveat{display:block;padding:20rpx;margin-top:18rpx;border-radius:20rpx;background:#fff4df;color:#8d6c37;font-size:23rpx;line-height:1.7}.finalization-card{border:2rpx solid #d7e7cc}.final-confirm{background:#36955a;font-weight:800}.direct-lock{background:#8b6844}
.feedback-card{margin-top:26rpx;padding:28rpx;border-radius:32rpx;background:#fff;box-shadow:0 12rpx 38rpx rgba(48,93,61,.07)}.feedback-head{display:flex;align-items:flex-start;justify-content:space-between;gap:14rpx}.feedback-head>text:first-child{font-size:29rpx;line-height:1.45;font-weight:800;color:#20352a}.feedback-badge{flex-shrink:0;padding:8rpx 12rpx;border-radius:99rpx;background:#e4f2dc;color:#46734e;font-size:19rpx;line-height:1.5}.feedback-note{display:block;margin-top:16rpx;font-size:23rpx;line-height:1.65;color:#6d786f}.saved-feedback{margin-top:22rpx;padding:22rpx;border-radius:22rpx;background:#eff6e9}.saved-title{display:block;font-size:25rpx;font-weight:800;color:#39794b}.feedback-text{display:block;margin-top:10rpx;font-size:23rpx;line-height:1.7;color:#647063;white-space:pre-wrap;word-break:break-word}.decision-choice{display:grid;grid-template-columns:1fr 1fr;gap:14rpx;margin-top:24rpx}.decision-choice button{margin:0;padding:18rpx 14rpx;border-radius:22rpx;background:#edf3e9;color:#55725a;font-size:23rpx;line-height:1.5}.decision-choice button.selected{background:#3d9860;color:white;font-weight:800}.field-label{display:block;margin-top:24rpx;font-size:23rpx;color:#41664a;font-weight:750}.feedback-input{box-sizing:border-box;width:100%;min-height:160rpx;margin-top:12rpx;padding:22rpx;border:2rpx solid #dbe7d4;border-radius:22rpx;background:#fbfdf9;color:#20352a;font-size:24rpx;line-height:1.7}.input-count{display:block;margin-top:8rpx;text-align:right;font-size:19rpx;color:#8b968b}.node-picker{display:flex;align-items:center;justify-content:space-between;gap:12rpx;padding:20rpx;margin-top:12rpx;border-radius:20rpx;background:#edf3e9;color:#4c6851;font-size:23rpx;line-height:1.6}.node-picker>text{flex-shrink:0}.submit-feedback,.restore-feedback,.revise-button,.recover-revision,.draft-conflict button{width:100%;min-height:78rpx;display:flex;align-items:center;justify-content:center;margin:22rpx 0 0;padding:18rpx 22rpx;border-radius:24rpx;font-size:24rpx;line-height:1.5;background:#20352a;color:white}.restore-feedback{min-height:64rpx;background:#e7f1e1;color:#4b7253}.revise-button{margin-top:24rpx;background:#37945a;font-weight:800}.node-feedback{display:inline-flex;align-items:center;justify-content:center;width:auto;min-height:54rpx;margin:18rpx 0 0;padding:8rpx 18rpx;border-radius:16rpx;background:#e2efda;color:#3f7b4c;font-size:20rpx;line-height:1.5}.member-feedback{margin-top:20rpx;padding:22rpx;border-radius:22rpx;background:#f4f8ef}.member-feedback-head{display:flex;justify-content:space-between;align-items:center;gap:14rpx;font-size:25rpx;font-weight:750;color:#34553c}.feedback-result{flex-shrink:0;padding:7rpx 12rpx;border-radius:99rpx;background:#e1efdb;color:#38804a;font-size:20rpx}.feedback-result.needs_changes{background:#ffeddd;color:#a76f30}.pending-feedback{display:block;margin-top:20rpx;padding:18rpx;border-radius:18rpx;background:#fff5df;color:#8c713d;font-size:22rpx;line-height:1.6}.action-error,.action-message{display:block;margin-top:16rpx;font-size:23rpx;line-height:1.65;white-space:pre-wrap;word-break:break-word}.action-error{color:#ad614c}.action-message{color:#507c52}.draft-conflict{margin-top:18rpx;padding:20rpx;border-radius:20rpx;background:#fff2d9;color:#94713d;font-size:22rpx;line-height:1.65}.draft-conflict button{margin-top:14rpx;background:#ece3cf;color:#77613a;font-size:21rpx}.revision-card{background:#f0f7e9}.revision-issues{margin-top:18rpx;padding:20rpx;border-radius:20rpx;background:#fff7e5}.revision-issues text{display:block;font-size:22rpx;line-height:1.65;color:#8b6c37}.version-limit{margin-top:24rpx;padding:24rpx;border-radius:26rpx;background:#fff3df;color:#8e7040;font-size:23rpx;line-height:1.7}.feedback-card button[disabled],.revise-button[disabled],.node-feedback[disabled]{opacity:.5}
.page{min-height:100vh;padding:28rpx 32rpx 70rpx;background:linear-gradient(180deg,#eef8e9,#fbfdf9)}.state{padding:100rpx 30rpx;text-align:center;color:#6d786f}.error{color:#b75f52}.summary{background:linear-gradient(135deg,#d7efcd,#eff8e9);border-radius:46rpx;padding:34rpx}.recommend{display:inline-flex;padding:9rpx 15rpx;border-radius:99rpx;background:#35a867;color:white;font-size:19rpx}.plan-name{display:block;font-size:40rpx;font-weight:800;margin-top:18rpx}.plan-summary{display:block;font-size:21rpx;color:#6d786f;line-height:1.5;margin-top:8rpx}.metrics{display:grid;grid-template-columns:repeat(3,1fr);gap:12rpx;margin-top:26rpx}.metrics view{background:rgba(255,255,255,.72);border-radius:24rpx;padding:20rpx}.metrics text:first-child{display:block;font-size:28rpx;font-weight:800}.metrics text:last-child{display:block;font-size:17rpx;color:#6d786f;margin-top:5rpx}.day-tabs{white-space:nowrap;margin-top:20rpx}.day-tab{display:inline-flex;width:auto;margin:0 10rpx 0 0;border-radius:22rpx;background:#e6eee3;color:#6d786f;font-size:21rpx;padding:4rpx 22rpx}.day-tab.active{background:#35a867;color:white}.city-card{display:flex;justify-content:space-between;align-items:center;background:#20352a;color:white;border-radius:34rpx;padding:26rpx 30rpx;margin-top:20rpx}.city-card text:first-child{display:block;font-size:19rpx;opacity:.7}.city-card view text:last-child{display:block;font-size:29rpx;font-weight:800;margin-top:7rpx}.city-emoji{font-size:44rpx}.timeline{position:relative;padding-top:22rpx}.node{display:grid;grid-template-columns:52rpx 1fr;gap:18rpx;margin-bottom:18rpx}.dot{width:50rpx;height:50rpx;border-radius:18rpx;background:#35a867;color:white;display:flex;align-items:center;justify-content:center;z-index:2}.dot.transport{background:#f5a94f}.node-card{background:white;border-radius:34rpx;padding:24rpx;box-shadow:0 12rpx 38rpx rgba(48,93,61,.09)}.time{display:block;font-size:19rpx;color:#35a867;font-weight:800}.node-title{display:block;font-size:27rpx;font-weight:800;margin-top:7rpx}.node-copy{display:block;font-size:20rpx;color:#6d786f;margin-top:7rpx}.inspiration{display:inline-flex;font-size:18rpx;color:#d25e61;background:#fff0f0;padding:9rpx 12rpx;border-radius:14rpx;margin-top:14rpx}

.page-actions{display:flex;justify-content:space-between;gap:16rpx;margin-bottom:22rpx}.page-actions button{margin:0;padding:0 22rpx;height:72rpx;border-radius:22rpx;font-size:23rpx;display:flex;align-items:center;justify-content:center}.back-button{background:#20352a;color:white}.refresh-button{background:#e3efdf;color:#376647}.stage-card,.read-error{padding:26rpx;border-radius:28rpx;margin-bottom:22rpx;background:#edf2ea}.stage-card>text:first-child,.read-error>text:first-child{display:block;font-size:27rpx;font-weight:800}.stage-card>text+text,.read-error>text+text{display:block;margin-top:10rpx;font-size:23rpx;line-height:1.6;color:#6d786f}.stage-card.waiting{background:#e7f2e3}.stage-card.warning{background:#fff4df;border-left:0;margin-top:0}.stage-card.success{background:#e2f2e5}.stage-card button{margin:18rpx 0 0;padding:0 20rpx;height:64rpx;border-radius:18rpx;background:#20352a;color:white;font-size:23rpx;display:flex;align-items:center;justify-content:center}.read-error{background:#fff0ed;color:#a45548}.warnings{margin-top:26rpx;padding:26rpx;border-radius:28rpx;background:#fff7e7}.warnings-title{display:block;color:#8e6227;font-weight:800;font-size:26rpx}.warnings-description{display:block;margin-top:10rpx;color:#786e5e;font-size:22rpx;line-height:1.6}.warnings .warning{margin-top:16rpx;padding:18rpx;border:0;border-radius:18rpx;background:rgba(255,255,255,.7)}.warnings .warning text{color:#685d4e;font-size:23rpx;font-weight:400;line-height:1.65;word-break:break-word}
</style>

<style scoped>
.warnings .needs-action{border-left:6rpx solid #b34e3c;background:#fff0ec}
.warning-item{margin-top:18rpx;padding-top:14rpx;border-top:1rpx solid #e7ddc7}
</style>
