<template>
  <view class="page">
    <view class="toolbar">
      <button class="back" :disabled="busy || Boolean(pageAction)" @click="requestExit">返回行程</button>
      <button class="reload" :loading="refreshing || loading" :disabled="refreshing || busy || Boolean(pageAction)" @click="readEditor">重新读取</button>
    </view>
    <view class="intro"><text class="eyebrow">MANUAL EDIT</text><text class="title">调整已确认行程</text><text class="intro-copy">修改将保存为人工修订，原确认与反馈不会变成对新安排的接受记录。</text></view>
    <view v-if="loading && !draft" class="state">正在读取可编辑的当前行程…</view>
    <view v-if="pageError || error" class="notice error"><text>{{ pageError || error }}</text></view>
    <view v-if="!loading && !draft && !error && !pageError" class="state">请由发起人从已确认的当前行程进入编辑。</view>
    <view v-if="authRequired && dirty" class="notice message"><text>未保存的修改暂存于本页。请点击“重新读取”恢复登录；离开或关闭本页仍会丢弃这些修改。</text></view>
    <template v-if="draft && trip && !authRequired">
      <view class="revision-card"><text>AI 版本 V{{ draft.version }} · 人工修订 {{ manualRevision ?? '待核对' }}</text><text :class="['draft-status', dirty ? 'changed' : '']">{{ dirty ? '有未保存修改' : '已与服务器同步' }}</text><text class="note">行程天数与所属版本保持不变。新增、删除或重排安排后，请重新核对时间和费用。</text></view>
      <view v-if="conflict || uncertain" class="notice conflict">
        <text class="notice-title">{{ conflict ? '检测到其他页面的修订' : '本次保存结果尚未确认' }}</text>
        <text>{{ conflict ? '当前输入仍保留在本页，无法覆盖服务器上的新修订。请先核对，再决定是否丢弃当前输入并重新载入。' : '为避免重复保存，暂时不能再次提交。重新读取只会核对结果；也可以在核对后丢弃本页输入并载入服务器版本。' }}</text>
        <button class="light" :disabled="busy || refreshing || Boolean(pageAction)" @click="discardDraft">丢弃本页输入并载入最新行程</button>
      </view>
      <view v-if="actionMessage" class="notice message"><text>{{ actionMessage }}</text></view>
      <view v-if="localIssues.length" class="issue-card">
        <text class="section-title">本地检查（{{ localIssues.length }}）</text>
        <view v-for="(issue, index) in localIssues" :key="`local-${issue.code}-${index}`" :class="['issue', issueSeverity(issue)]"><text>{{ issueText(issue) }}</text><button v-if="issueNodeId(issue)" @click="locateIssue(issue)">定位安排</button></view>
      </view>
      <view v-if="issues.length" class="issue-card">
        <text class="section-title">保存校验与提醒（{{ issues.length }}）</text>
        <view v-for="(issue, index) in issues" :key="`server-${index}`" :class="['issue', issueSeverity(issue)]"><text>{{ issueText(issue) }}</text><button v-if="issueNodeId(issue)" @click="locateIssue(issue)">定位安排</button></view>
      </view>
      <view class="card">
        <text class="section-title">行程概况</text>
        <text class="field-label">行程名称</text><input class="input" :value="draft.name" :maxlength="-1" :disabled="formLocked" @input="updatePlanText('name', $event)" />
        <text class="field-label">行程说明</text><textarea class="textarea" :value="draft.summary" :maxlength="-1" :disabled="formLocked" auto-height @input="updatePlanText('summary', $event)" />
        <text class="field-label">旅行节奏</text><picker :range="paceChoices" range-key="label" :value="paceIndex" :disabled="formLocked" @change="choosePace"><view class="picker">{{ paceChoices[paceIndex].label }}<text>⌄</text></view></picker>
        <text class="field-label">总人均费用估算（元）</text><input class="input" type="digit" :value="costText(draft.estimated_cost_per_member)" :disabled="formLocked" @input="updateTotalCost" />
        <text class="note">节点和现有交通费用合计 {{ costSubtotalLabel }}。总额可包含其他费用，保存时会扣除失效路线的费用。</text>
        <button class="light" :disabled="formLocked || !Number.isFinite(costSubtotal)" @click="useCostSubtotal">按节点和交通费用更新总人均估算</button>
      </view>
      <view v-for="day in draft.days" :key="day.day" class="day-card">
        <view class="day-heading"><text>第 {{ day.day }} 天</text><text>{{ day.nodes.length }} 项安排</text></view>
        <text class="field-label">当天主题城市</text><picker :range="cityChoices" :value="cityIndex(day.city)" :disabled="formLocked" @change="chooseDayCity(day.day, $event)"><view class="picker">{{ day.city || '选择城市' }}<text>⌄</text></view></picker>
        <text class="field-label">当天主题</text><input class="input" :value="day.theme" :maxlength="-1" :disabled="formLocked" @input="updateDayTheme(day.day, $event)" />
        <view v-for="(node, nodeIndex) in day.nodes" :id="nodeAnchor(day.day, nodeIndex)" :key="node.id" class="node-card">
          <view class="node-heading"><text>{{ nodeIndex + 1 }}. {{ node.title || '未命名安排' }}</text><button class="delete" :disabled="formLocked" @click="deleteNode(node.id)">删除</button></view>
          <view class="reorder"><button :disabled="formLocked || nodeIndex === 0" @click="shiftNode(node.id, day.day, nodeIndex - 1)">上移</button><button :disabled="formLocked || nodeIndex === day.nodes.length - 1" @click="shiftNode(node.id, day.day, nodeIndex + 1)">下移</button><picker :range="dayChoices" range-key="label" :value="dayIndex(day.day)" :disabled="formLocked" @change="moveAcrossDays(node.id, day.day, $event)"><view class="move-day">移到其他天 ⌄</view></picker></view>
          <text class="field-label">安排名称</text><input class="input" :value="node.title" :maxlength="-1" :disabled="formLocked" @input="updateNodeText(node.id, 'title', $event)" />
          <view class="two-cols">
            <view><text class="field-label">类型</text><picker :range="nodeTypes" range-key="label" :value="nodeTypeIndex(node.type)" :disabled="formLocked" @change="chooseNodeType(node.id, $event)"><view class="picker">{{ nodeTypes[nodeTypeIndex(node.type)].label }}<text>⌄</text></view></picker></view>
            <view><text class="field-label">所在城市</text><picker :range="cityChoices" :value="cityIndex(node.city)" :disabled="formLocked" @change="chooseNodeCity(node.id, $event)"><view class="picker">{{ node.city || '选择城市' }}<text>⌄</text></view></picker></view>
          </view>
          <view class="two-cols"><view><text class="field-label">开始时间</text><picker mode="time" :value="node.start_time" :disabled="formLocked" @change="updateNodeText(node.id, 'start_time', $event)"><view class="picker">{{ node.start_time }}<text>⌄</text></view></picker></view><view><text class="field-label">结束时间</text><picker mode="time" :value="node.end_time" :disabled="formLocked" @change="updateNodeText(node.id, 'end_time', $event)"><view class="picker">{{ node.end_time }}<text>⌄</text></view></picker></view></view>
          <text v-if="isUnverifiedLocation(node)" class="note">地点待核实。{{ node.estimated_cost > 0 ? '你填写的估算已计入当前节点合计，实际价格仍待核实。' : '费用未知，未计入当前费用合计；可填写个人估算，0不代表免费。' }}</text>
          <text v-else-if="node.cost_status === 'unknown' && node.estimated_cost === 0" class="note">{{ node.type === 'meal' ? '餐饮人均费用待核实。可留空，也可填写个人估算。' : '费用待核实。可留空，也可填写个人估算。' }}</text>
          <text class="field-label">此安排的人均费用估算（元）</text><input class="input" type="digit" :value="node.estimated_cost === 0 && node.cost_status !== 'verified' && node.cost_status !== 'estimated' ? '' : costText(node.estimated_cost)" placeholder="可填写估算费用" :disabled="formLocked" @input="updateNodeCost(node.id, $event)" />
          <text class="field-label">安排说明</text><textarea class="textarea" :value="node.description" :maxlength="-1" :disabled="formLocked" auto-height @input="updateNodeText(node.id, 'description', $event)" />
          <view class="place-note"><text>{{ node.poi_id ? '此安排已关联目录地点。名称、费用和时间仍需核对。' : '自定义安排：地点、营业时间与交通条件仍需核实。' }}</text></view>
          <view class="place-actions"><button :disabled="formLocked" @click="openCatalog(node.id)">搜索并关联地点</button><button v-if="node.poi_id" :disabled="formLocked" @click="unlinkPoi(node.id)">解除地点关联</button></view>
          <view v-if="catalogNodeId === node.id" class="catalog-panel">
            <text class="note">从 {{ node.city }} 的目录中选择地点。关联时会带入餐饮参考人均消费或景点门票。费用未知时可留空。</text>
            <view class="search-row"><input class="input" :value="catalogQuery" :disabled="formLocked" placeholder="输入地点名称关键词" @input="updateCatalogQuery" /><button :disabled="formLocked || catalogLoading" :loading="catalogLoading" @click="searchCatalog(false)">搜索</button></view>
            <text v-if="catalogError" class="inline-error">{{ catalogError }}</text>
            <view v-for="poi in catalogResults" :key="poi.id" class="catalog-item"><view><text class="poi-name">{{ poi.name }}</text><text class="note">{{ poi.city || poi.province || '地区待核实' }} · {{ catalogCostLabel(poi) }}</text></view><button :disabled="formLocked || catalogLoading" @click="selectPoi(node.id, poi)">关联</button></view>
            <text v-if="catalogSearched && !catalogResults.length && !catalogLoading && !catalogError" class="note">本地目录暂无匹配项。可以保留自定义安排，并自行核实地点信息。</text>
            <button v-if="catalogHasMore" class="light" :disabled="formLocked || catalogLoading" @click="searchCatalog(true)">继续加载地点</button>
            <button class="light" :disabled="catalogLoading" @click="closeCatalog">收起地点搜索</button>
          </view>
        </view>
        <button class="add-node" :disabled="formLocked" @click="createNode(day.day)">＋ 新增当天安排</button>
        <text class="note">上下移动和跨天移动只改变排列，不会自动修改开始、结束时间。</text>
      </view>
      <view v-if="draft.warnings.length" class="warning-card"><text class="section-title">待核实与提醒（{{ draft.warnings.length }}）</text><text v-for="(warning, index) in draft.warnings" :key="`${index}-${warning}`" class="warning">{{ index + 1 }}. {{ warning }}</text></view>
      <view class="save-card"><text class="note">只有通过校验才会保存。保存后人工修订号增加，AI 版本不变；原确认记录不代表全员已接受这些修改。</text><button class="save" :loading="busy || pageAction === 'save'" :disabled="!canSave" @click="saveChanges">保存人工修订</button><button class="light" :disabled="busy || refreshing || Boolean(pageAction) || !dirty && !conflict && !uncertain" @click="discardDraft">丢弃本页输入并重新载入</button><text v-if="!dirty" class="note">当前没有待保存的修改。</text><text v-else-if="hasLocalErrors" class="note">请先处理上方本地检查中的错误，再保存。</text></view>
    </template>
  </view>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { onBackPress, onHide, onLoad, onShow, onUnload } from '@dcloudio/uni-app'
import { ensureLogin } from '../../services/modules/auth'
import { catalogApi } from '../../services/modules/catalog'
import { useManualPlan } from '../../composables/useManualPlan'
import { clonePlan, addNode, removeNode, moveNode, validateManualPlan, calculateManualCostSubtotal, makeNewNode, parseCostInput,
  setNodeCostEstimate, catalogPoiCost, attachCatalogPoi } from '../../services/manual-plan-draft'
import type { Plan, TimelineNode } from '../../types/plan'
import { isUnverifiedLocation } from '../../services/plan-cost'
import type { Poi } from '../../types/catalog'
import type { ApiValidationIssue } from '../../types/api'

const tripId = ref(''), userId = ref(''), loading = ref(true), pageError = ref(''), pageAction = ref(''), actionMessage = ref('')
const { trip, base, draft, manualRevision, loaded, refreshing, busy, dirty, error, issues, conflict, uncertain, authRequired,
  resume, refresh, save, setDraft, discardAndReload, pause } = useManualPlan(tripId, userId)
const paceChoices = [{ key: 'relaxed', label: '轻松' }, { key: 'balanced', label: '适中' }, { key: 'packed', label: '紧凑' }] as const
const nodeTypes = [{ key: 'poi', label: '景点' }, { key: 'meal', label: '用餐' }, { key: 'rest', label: '休整' }, { key: 'intercity_transport', label: '城际交通' }] as const
const paceIndex = computed(() => Math.max(0, paceChoices.findIndex((item) => item.key === draft.value?.pace)))
const cityChoices = computed(() => [...new Set(trip.value?.cities.map((item) => item.city) || [])])
const dayChoices = computed(() => draft.value?.days.map((day) => ({ day: day.day, label: `第 ${day.day} 天 · ${day.city}` })) || [])
const permitted = computed(() => Boolean(!loading.value && !pageError.value && loaded.value && draft.value && base.value && trip.value
  && trip.value.status === 'confirmed' && trip.value.organizer_id === userId.value
  && trip.value.members.some((member) => member.id === userId.value)
  && draft.value.id === base.value.id && draft.value.version === base.value.version))
const formLocked = computed(() => !permitted.value || busy.value || refreshing.value || Boolean(pageAction.value) || conflict.value || uncertain.value)
const localIssues = computed(() => draft.value && trip.value ? validateManualPlan(draft.value, trip.value, base.value || undefined) : [])
const hasLocalErrors = computed(() => localIssues.value.some((issue) => issue.severity === 'error'))
const saveAllowed = computed(() => permitted.value && dirty.value && !busy.value && !refreshing.value && !conflict.value && !uncertain.value && !hasLocalErrors.value)
const canSave = computed(() => saveAllowed.value && !pageAction.value)
const costSubtotal = computed(() => draft.value ? calculateManualCostSubtotal(draft.value, base.value ?? draft.value) : NaN)
const costSubtotalLabel = computed(() => Number.isFinite(costSubtotal.value) ? `¥${costSubtotal.value.toFixed(2)}` : '待核对')
const catalogNodeId = ref(''), catalogQuery = ref(''), catalogResults = ref<Poi[]>([]), catalogLoading = ref(false), catalogError = ref('')
const catalogHasMore = ref(false), catalogSearched = ref(false)
let catalogOffset = 0, catalogRevision = 0, visible = false, lifecycle = 0, exitApproved = false, nativeAlertEnabled = false
let refreshTimer: ReturnType<typeof setInterval> | null = null
let initialRead: { epoch: number; promise: Promise<void> } | null = null

function current(epoch: number, requestedTrip = tripId.value, requestedUser = userId.value) {
  return visible && lifecycle === epoch && tripId.value === requestedTrip && userId.value === requestedUser
}
function eventValue(event: unknown): unknown {
  return event && typeof event === 'object' && 'detail' in event && event.detail && typeof event.detail === 'object' && 'value' in event.detail ? event.detail.value : undefined
}
function textValue(event: unknown) { const value = eventValue(event); return typeof value === 'string' ? value : undefined }
function costText(value: number) { return Number.isFinite(value) ? String(value) : '' }
function cityIndex(city: string) { return Math.max(0, cityChoices.value.indexOf(city)) }
function dayIndex(day: number) { return Math.max(0, dayChoices.value.findIndex((item) => item.day === day)) }
function nodeTypeIndex(type: TimelineNode['type']) { return Math.max(0, nodeTypes.findIndex((item) => item.key === type)) }
function nodeAnchor(day: number, index: number) { return `edit-node-${day}-${index}` }
function findNode(plan: Plan, id: string) { return plan.days.flatMap((day) => day.nodes).find((node) => node.id === id) }
function mutate(change: (plan: Plan) => void) {
  if (formLocked.value || !draft.value) return
  const candidate = clonePlan(draft.value)
  change(candidate); setDraft(candidate); actionMessage.value = ''
}
function updatePlanText(key: 'name' | 'summary', event: unknown) { const value = textValue(event); if (value !== undefined) mutate((plan) => { plan[key] = value }) }
function updateTotalCost(event: unknown) { const value = textValue(event); if (value !== undefined) mutate((plan) => { plan.estimated_cost_per_member = parseCostInput(value) }) }
function useCostSubtotal() { if (Number.isFinite(costSubtotal.value)) mutate((plan) => { plan.estimated_cost_per_member = Number(costSubtotal.value.toFixed(2)) }) }
function choosePace(event: unknown) { const item = paceChoices[Number(eventValue(event))]; if (item) mutate((plan) => { plan.pace = item.key }) }
function updateDayTheme(day: number, event: unknown) { const value = textValue(event); if (value !== undefined) mutate((plan) => { const item = plan.days.find((item) => item.day === day); if (item) item.theme = value }) }
function chooseDayCity(day: number, event: unknown) { const city = cityChoices.value[Number(eventValue(event))]; if (city) mutate((plan) => { const item = plan.days.find((item) => item.day === day); if (item) item.city = city }) }
function updateNodeText(id: string, key: 'title' | 'description' | 'start_time' | 'end_time', event: unknown) { const value = textValue(event); if (value !== undefined) mutate((plan) => { const node = findNode(plan, id); if (node) node[key] = value }) }
function updateNodeCost(id: string, event: unknown) { const value = textValue(event); if (value !== undefined) mutate((plan) => { const node = findNode(plan, id); if (node) setNodeCostEstimate(node, value) }) }
function chooseNodeCity(id: string, event: unknown) { const city = cityChoices.value[Number(eventValue(event))]; if (city) mutate((plan) => { const node = findNode(plan, id); if (node && node.city !== city) { node.city = city; node.poi_id = null } }); if (catalogNodeId.value === id) closeCatalog() }
function chooseNodeType(id: string, event: unknown) { const item = nodeTypes[Number(eventValue(event))]; if (item) mutate((plan) => { const node = findNode(plan, id); if (node && node.type !== item.key) { node.type = item.key; node.poi_id = null } }) }

function clock(minutes: number) { return `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}` }
function createNode(dayNumber: number) {
  if (formLocked.value || !draft.value) return
  const day = draft.value.days.find((item) => item.day === dayNumber)
  if (!day) return
  const node = makeNewNode(day.city || cityChoices.value[0] || '')
  const lastEnd = day.nodes[day.nodes.length - 1]?.end_time
  const match = lastEnd?.match(/^(\d{2}):(\d{2})$/)
  if (match) {
    const start = Math.min(23 * 60, Number(match[1]) * 60 + Number(match[2]) + 15)
    node.start_time = clock(start); node.end_time = clock(Math.min(23 * 60 + 59, start + 60))
  }
  setDraft(addNode(draft.value, dayNumber, node)); actionMessage.value = '已在当天末尾新增休整安排，请核对时间、类型与费用。'
  void nextTick(() => locateNode(node.id))
}
function shiftNode(id: string, targetDay: number, targetIndex: number) {
  if (formLocked.value || !draft.value) return
  setDraft(moveNode(draft.value, id, targetDay, targetIndex)); actionMessage.value = '排列已调整，开始和结束时间没有自动改变。请检查本地提示。'
}
function moveAcrossDays(id: string, sourceDay: number, event: unknown) {
  const target = dayChoices.value[Number(eventValue(event))]
  if (formLocked.value || !draft.value || !target || target.day === sourceDay) return
  const day = draft.value.days.find((item) => item.day === target.day)
  if (!day) return
  shiftNode(id, target.day, day.nodes.length)
}
function confirmAction(title: string, content: string, confirmText: string) {
  return new Promise<boolean>((resolve) => uni.showModal({ title, content, confirmText, success: (result) => resolve(result.confirm), fail: () => resolve(false) }))
}
async function deleteNode(id: string) {
  if (formLocked.value || !draft.value) return
  const node = findNode(draft.value, id)
  if (!node) return
  const epoch = lifecycle, requestedTrip = tripId.value, requestedUser = userId.value, revision = manualRevision.value
  pageAction.value = 'delete'
  try {
    if (!await confirmAction('删除这项安排？', `将从本页草稿中删除“${node.title || '未命名安排'}”。保存通过校验后才会更新服务器。`, '删除安排')) return
    if (!current(epoch, requestedTrip, requestedUser) || !draft.value) return
    if (manualRevision.value !== revision || conflict.value || uncertain.value) { actionMessage.value = '行程状态已更新，请核对当前草稿后再删除。'; return }
    setDraft(removeNode(draft.value, id)); actionMessage.value = '已从草稿中删除安排，尚未保存。'
    if (catalogNodeId.value === id) closeCatalog()
  } finally { if (current(epoch, requestedTrip, requestedUser)) pageAction.value = '' }
}
function issueText(issue: ApiValidationIssue) { return 'message' in issue ? issue.message : `${issue.loc.join('.')}：${issue.msg}` }
function issueSeverity(issue: ApiValidationIssue) { return 'severity' in issue ? issue.severity : 'error' }
function issueNodeId(issue: ApiValidationIssue): string | null {
  if ('node_id' in issue) return issue.node_id
  if (!draft.value) return null
  const dayIndexAt = issue.loc.indexOf('days'), nodeIndexAt = issue.loc.indexOf('nodes')
  const day = Number(issue.loc[dayIndexAt + 1]), node = Number(issue.loc[nodeIndexAt + 1])
  return dayIndexAt >= 0 && nodeIndexAt >= 0 ? draft.value.days[day]?.nodes[node]?.id || null : null
}
function locateIssue(issue: ApiValidationIssue) { const id = issueNodeId(issue); if (id) locateNode(id) }
function locateNode(id: string) {
  if (!draft.value) return
  for (const day of draft.value.days) { const index = day.nodes.findIndex((node) => node.id === id); if (index >= 0) { uni.pageScrollTo({ selector: `#${nodeAnchor(day.day, index)}`, duration: 200 }); return } }
}

function resetCatalogSearch() {
  catalogRevision += 1; catalogResults.value = []; catalogError.value = ''; catalogLoading.value = false
  catalogHasMore.value = false; catalogSearched.value = false; catalogOffset = 0
}
function closeCatalog() { resetCatalogSearch(); catalogNodeId.value = '' }
function openCatalog(id: string) {
  if (formLocked.value || !draft.value || !findNode(draft.value, id)) return
  closeCatalog(); catalogNodeId.value = id; catalogQuery.value = ''
}
function updateCatalogQuery(event: unknown) {
  const value = textValue(event)
  if (value === undefined || formLocked.value || value === catalogQuery.value) return
  catalogQuery.value = value
  resetCatalogSearch()
}
async function searchCatalog(more: boolean) {
  if (formLocked.value || catalogLoading.value || !draft.value || more && !catalogHasMore.value) return
  const node = findNode(draft.value, catalogNodeId.value)
  if (!node) return
  if (!more) resetCatalogSearch()
  const epoch = lifecycle, request = ++catalogRevision, requestedTrip = tripId.value, requestedUser = userId.value
  const requestedNode = node.id, requestedCity = node.city, keyword = catalogQuery.value.trim(), offset = more ? catalogOffset : 0
  catalogLoading.value = true; catalogError.value = ''
  try {
    const results = await catalogApi.listPois({ city: requestedCity, keyword: keyword || undefined, limit: 20, offset })
    if (!current(epoch, requestedTrip, requestedUser) || request !== catalogRevision || catalogNodeId.value !== requestedNode
      || !draft.value || findNode(draft.value, requestedNode)?.city !== requestedCity) return
    const combined = more ? [...catalogResults.value, ...results] : results
    catalogResults.value = [...new Map(combined.map((poi) => [poi.id, poi])).values()]
    catalogOffset = offset + results.length; catalogHasMore.value = results.length === 20; catalogSearched.value = true
  } catch (caught) {
    if (current(epoch, requestedTrip, requestedUser) && request === catalogRevision) catalogError.value = caught instanceof Error ? caught.message : '目录暂时无法读取，请重试。'
  } finally { if (current(epoch, requestedTrip, requestedUser) && request === catalogRevision) catalogLoading.value = false }
}
function catalogCostLabel(poi: Poi) {
  const cost = catalogPoiCost(poi)
  const label = poi.category === 'meal' ? '餐饮参考人均' : '目录门票'
  return cost === null ? `${label}待核实` : `${label} ¥${cost}`
}
function selectPoi(id: string, poi: Poi) {
  if (formLocked.value) return
  mutate((plan) => {
    const node = findNode(plan, id)
    if (node) attachCatalogPoi(node, poi, cityChoices.value)
  })
  closeCatalog()
  actionMessage.value = catalogPoiCost(poi) === null ? '已关联地点。费用待核实，可留空或填写个人估算。'
    : `已关联地点并填入${catalogCostLabel(poi)}。请核对实际费用和时间。`
}
function unlinkPoi(id: string) { mutate((plan) => { const node = findNode(plan, id); if (node) node.poi_id = null }); actionMessage.value = '已解除目录地点关联，请自行核实安排与相关条件。' }

async function saveChanges() {
  if (!canSave.value) return
  const epoch = lifecycle, requestedTrip = tripId.value, requestedUser = userId.value, revision = manualRevision.value
  pageAction.value = 'save'; actionMessage.value = ''
  try {
    if (!await confirmAction('保存人工修订？', '保存将更新完整行程，并继续保留原确认与反馈记录。原确认不表示成员已经接受本次修改；仍需由小队核对修改后的安排。', '确认保存')) return
    if (!current(epoch, requestedTrip, requestedUser)) return
    if (!saveAllowed.value || manualRevision.value !== revision) { actionMessage.value = '草稿或服务器状态已变化，请先核对上方提示。'; return }
    const saved = await save()
    if (!current(epoch, requestedTrip, requestedUser)) return
    actionMessage.value = saved ? `修改已保存为人工修订 ${manualRevision.value}，AI 版本仍为 V${draft.value?.version}。请与小队核对最新安排。` : error.value || '本次修改尚未确认保存，请查看校验或冲突提示。'
  } finally { if (current(epoch, requestedTrip, requestedUser)) pageAction.value = '' }
}
async function discardDraft() {
  if (busy.value || refreshing.value || pageAction.value) return
  const epoch = lifecycle, requestedTrip = tripId.value, requestedUser = userId.value
  pageAction.value = 'discard'
  try {
    if (!await confirmAction('丢弃本页输入？', '当前尚未保存的输入将被丢弃，随后读取服务器上的最新行程。不会覆盖或删除服务器上的修订。', '丢弃重载')) return
    if (!current(epoch, requestedTrip, requestedUser)) return
    await discardAndReload()
    if (current(epoch, requestedTrip, requestedUser)) { closeCatalog(); actionMessage.value = draft.value && !error.value ? '已载入服务器上的最新行程。' : '' }
  } finally { if (current(epoch, requestedTrip, requestedUser)) pageAction.value = '' }
}
function navigateBackToPlan() {
  exitApproved = true
  disableNativeLeaveAlert()
  const pages = getCurrentPages() as Array<{ route?: string; options?: Record<string, string> }>
  const previous = pages[pages.length - 2]
  const fail = () => { exitApproved = false; syncNativeLeaveAlert(); uni.showToast({ title: '暂时无法返回，请重试', icon: 'none' }) }
  if (previous?.route === 'pages/plan/plan' && previous.options?.tripId === tripId.value) uni.navigateBack({ fail })
  else uni.redirectTo({ url: `/pages/plan/plan?tripId=${encodeURIComponent(tripId.value)}`, fail })
}
async function requestExit() {
  if (!visible || pageAction.value) return
  if (busy.value) { uni.showToast({ title: '正在保存，请稍候', icon: 'none' }); return }
  const epoch = lifecycle, requestedTrip = tripId.value, requestedUser = userId.value
  pageAction.value = 'leave'
  try {
    if (dirty.value && !await confirmAction('离开编辑页面？', '当前未保存的修改只保留在本页，离开后会丢失。已经保存到服务器的行程不会改变。', '放弃离开')) return
    if (current(epoch, requestedTrip, requestedUser)) navigateBackToPlan()
  } finally { if (current(epoch, requestedTrip, requestedUser)) pageAction.value = '' }
}
function disableNativeLeaveAlert() {
  // #ifdef MP-WEIXIN
  if (nativeAlertEnabled && typeof uni.disableAlertBeforeUnload === 'function') uni.disableAlertBeforeUnload()
  // #endif
  nativeAlertEnabled = false
}
function syncNativeLeaveAlert() {
  // #ifdef MP-WEIXIN
  if (dirty.value && visible && typeof uni.enableAlertBeforeUnload === 'function') {
    uni.enableAlertBeforeUnload({ message: '行程修改尚未保存，确定离开编辑吗？' }); nativeAlertEnabled = true
  } else disableNativeLeaveAlert()
  // #endif
}
watch(dirty, syncNativeLeaveAlert)
watch(manualRevision, () => closeCatalog())
watch([tripId, userId], () => { closeCatalog(); actionMessage.value = ''; pageError.value = '' }, { flush: 'sync' })
function beforeUnload(event: BeforeUnloadEvent) { if (dirty.value && !exitApproved) { event.preventDefault(); event.returnValue = '' } }
onMounted(() => {
  // #ifdef H5
  window.addEventListener('beforeunload', beforeUnload)
  // #endif
})
onUnmounted(() => {
  // #ifdef H5
  window.removeEventListener('beforeunload', beforeUnload)
  // #endif
  disableNativeLeaveAlert()
})
onBackPress(() => { if (exitApproved) return false; if (dirty.value || busy.value || pageAction.value) { void requestExit(); return true } return false })

async function loadEditor(epoch: number) {
  const requestedTrip = tripId.value
  if (!visible || lifecycle !== epoch) return
  loading.value = true; pageError.value = ''
  try {
    const user = await ensureLogin()
    if (!visible || lifecycle !== epoch || tripId.value !== requestedTrip) return
    userId.value = user.id
    await resume()
    if (!current(epoch, requestedTrip, user.id)) return
  } catch (caught) {
    if (visible && lifecycle === epoch && tripId.value === requestedTrip) pageError.value = caught instanceof Error ? caught.message : '暂时无法读取编辑环境，请重新连接。'
  } finally { if (visible && lifecycle === epoch && tripId.value === requestedTrip) loading.value = false }
}
async function readEditor() {
  if (!visible || busy.value || pageAction.value) return
  if (initialRead?.epoch === lifecycle) return initialRead.promise
  const entry = { epoch: lifecycle, promise: loadEditor(lifecycle) }
  initialRead = entry
  try { return await entry.promise } finally { if (initialRead === entry) initialRead = null }
}
function stopReading() {
  visible = false; lifecycle += 1; pause(); catalogRevision += 1; catalogLoading.value = false
  if (refreshTimer) clearInterval(refreshTimer)
  refreshTimer = null; pageAction.value = ''; disableNativeLeaveAlert()
}
onLoad((options) => { tripId.value = String(options?.tripId || '') })
onShow(() => {
  visible = true; lifecycle += 1; exitApproved = false; syncNativeLeaveAlert(); void readEditor()
  if (refreshTimer) clearInterval(refreshTimer)
  refreshTimer = setInterval(() => { if (visible && !busy.value && !pageAction.value) void refresh() }, 5000)
})
onHide(stopReading)
onUnload(stopReading)
</script>

<style scoped>
.page{min-height:100vh;padding:28rpx 32rpx 70rpx;background:linear-gradient(180deg,#edf7e8,#fbfdf9);color:#243c2b}.toolbar{display:flex;justify-content:space-between;gap:16rpx}.toolbar button{margin:0;padding:0 24rpx;height:72rpx;display:flex;align-items:center;justify-content:center;border-radius:22rpx;font-size:23rpx}.back{background:#20392a;color:white}.reload{background:#e4efde;color:#4d7154}.intro{padding:34rpx 6rpx 28rpx}.eyebrow{display:block;letter-spacing:3rpx;font-size:19rpx;color:#7a917b}.title{display:block;margin-top:9rpx;font-size:43rpx;font-weight:850}.intro-copy{display:block;margin-top:16rpx;color:#768273;font-size:23rpx;line-height:1.7}.state{padding:100rpx 24rpx;text-align:center;font-size:25rpx;line-height:1.7;color:#788675}.revision-card,.card,.day-card,.save-card,.warning-card,.issue-card{margin-bottom:24rpx;padding:28rpx;border-radius:32rpx;background:white;box-shadow:0 12rpx 38rpx rgba(48,93,61,.06)}.revision-card{background:#e3f1d9}.revision-card>text:first-child{font-size:26rpx;font-weight:800}.draft-status{display:inline-flex;margin-left:15rpx;padding:7rpx 12rpx;border-radius:99rpx;background:#edf6e8;color:#4e7e56;font-size:19rpx}.draft-status.changed{background:#fff2d6;color:#9b7635}.section-title{display:block;font-size:28rpx;font-weight:800;line-height:1.55}.field-label{display:block;margin-top:24rpx;margin-bottom:10rpx;font-size:23rpx;font-weight:750;color:#4a6b4c}.input,.textarea{box-sizing:border-box;width:100%;padding:20rpx 22rpx;border:2rpx solid #dce7d6;border-radius:20rpx;background:#fbfdf9;color:#2b4530;font-size:24rpx;line-height:1.65}.input{height:80rpx}.textarea{min-height:130rpx}.picker{display:flex;align-items:center;justify-content:space-between;gap:10rpx;min-height:78rpx;box-sizing:border-box;padding:18rpx 20rpx;border-radius:20rpx;background:#edf4e8;color:#4d6e52;font-size:23rpx;line-height:1.5}.picker>text{flex-shrink:0}.two-cols{display:grid;grid-template-columns:1fr 1fr;gap:16rpx}.note{display:block;margin-top:16rpx;font-size:22rpx;line-height:1.7;color:#7b8776}.light,.add-node,.save{display:flex;align-items:center;justify-content:center;width:100%;min-height:76rpx;margin:20rpx 0 0;padding:16rpx 20rpx;border-radius:22rpx;background:#e8f1e1;color:#466f4c;font-size:23rpx;line-height:1.55}.day-card{padding:28rpx 22rpx;background:#f5f9f0}.day-heading{display:flex;align-items:center;justify-content:space-between;gap:16rpx;font-size:31rpx;font-weight:850}.day-heading>text:last-child{font-size:21rpx;font-weight:500;color:#83947e}.node-card{margin-top:24rpx;padding:24rpx;border-radius:28rpx;background:white;border:2rpx solid #e2ebdc}.node-heading{display:flex;align-items:flex-start;justify-content:space-between;gap:18rpx}.node-heading>text{flex:1;font-size:26rpx;font-weight:800;line-height:1.6;word-break:break-word}.delete{flex-shrink:0;min-height:52rpx;margin:0;padding:7rpx 15rpx;border-radius:15rpx;background:#fff0e9;color:#ac705a;font-size:20rpx;line-height:1.5}.reorder{display:grid;grid-template-columns:1fr 1fr 1.6fr;gap:10rpx;margin-top:20rpx}.reorder button,.move-day{display:flex;align-items:center;justify-content:center;min-height:58rpx;margin:0;padding:10rpx;border-radius:16rpx;background:#eaf2e3;color:#54775a;font-size:20rpx;line-height:1.45;box-sizing:border-box}.place-note{padding:18rpx;margin-top:20rpx;border-radius:18rpx;background:#f3f6ef;color:#7b8771;font-size:21rpx;line-height:1.65}.place-actions{display:flex;gap:12rpx;margin-top:16rpx}.place-actions button{flex:1;min-height:60rpx;margin:0;padding:12rpx;border-radius:16rpx;background:#e5efdc;color:#53734e;font-size:21rpx;line-height:1.45}.catalog-panel{margin-top:20rpx;padding:20rpx;border-radius:22rpx;background:#f4f7ed}.search-row{display:flex;align-items:center;gap:10rpx;margin-top:16rpx}.search-row .input{flex:1;min-width:0}.search-row button{flex-shrink:0;height:76rpx;margin:0;padding:12rpx 16rpx;border-radius:18rpx;background:#477b50;color:white;font-size:21rpx;line-height:1.5}.catalog-item{display:flex;align-items:center;gap:14rpx;margin-top:18rpx;padding-top:18rpx;border-top:2rpx solid #e3eadb}.catalog-item>view{flex:1;min-width:0}.poi-name{font-size:24rpx;line-height:1.6;font-weight:750;word-break:break-word}.catalog-item .note{margin-top:6rpx}.catalog-item button{flex-shrink:0;margin:0;padding:10rpx 16rpx;border-radius:16rpx;background:#dcebd1;color:#4a744d;font-size:20rpx;line-height:1.5}.notice{padding:24rpx;margin-bottom:22rpx;border-radius:26rpx;font-size:23rpx;line-height:1.75;white-space:pre-wrap;word-break:break-word}.notice-title{display:block;font-size:27rpx;font-weight:800;margin-bottom:12rpx}.notice.error{background:#fff0e8;color:#a96750}.notice.conflict{background:#fff1d5;color:#98713a}.notice.message{background:#e9f3e0;color:#56774e}.issue-card{background:#fff7e7}.issue{padding:18rpx 0;border-bottom:2rpx solid #f0e8d7;font-size:23rpx;line-height:1.7;color:#8d7543;word-break:break-word}.issue:last-child{border-bottom:0}.issue.error{color:#a55d49}.issue button{display:inline-flex;align-items:center;justify-content:center;min-height:52rpx;margin:10rpx 0 0;padding:8rpx 16rpx;border-radius:16rpx;background:#eee4ce;color:#81683a;font-size:20rpx;line-height:1.5}.warning-card{background:#fff7e8}.warning{display:block;margin-top:16rpx;font-size:23rpx;line-height:1.7;color:#8b7448;word-break:break-word}.inline-error{display:block;margin-top:16rpx;font-size:22rpx;line-height:1.7;color:#a56650}.add-node{background:#e0eed3;font-weight:800}.save{background:#2b7145;color:white;font-weight:800;font-size:26rpx}.save-card{margin-top:28rpx}.save-card>.note:first-child{margin-top:0}button[disabled]{opacity:.5}
</style>
