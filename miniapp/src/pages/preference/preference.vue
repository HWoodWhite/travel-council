<template>
  <view :class="['page', !canEdit && 'locked-page']">
    <view class="intro">
      <text class="kicker">MY TRAVEL NEEDS</text>
      <view class="title-row"><text class="title">告诉我们你真正需要什么</text><button v-if="canEdit" @click="applyTemplate">模版填入</button></view>
      <text class="subtitle">你的具体答案只用于规划；其他成员只会看到“是否已提交”。</text>
      <text v-if="!formReady || !statusReady" class="locked">{{ statusError || '正在读取需求并确认是否仍可修改…' }}</text>
      <text v-else-if="!canEdit" class="locked">V1 规划已开始，原始需求已锁定。后续调整请通过行程反馈与协商提出；本页尚未提交的修改不会进入本轮规划。</text>
      <text v-else-if="submitted" class="locked">✓ 已提交。V1 开始生成前仍可修改，确认修改后会更新本次提交。</text>
      <button v-if="statusError" class="status-retry" @click="retryRead">重新读取</button>
    </view>

    <view class="card hard">
      <view class="card-title"><view class="number">1</view><view><text>预算 *</text><text>预算会作为行程规划的硬约束</text></view></view>
      <text class="label">本次集体行程个人预算</text>
      <view class="money"><text>¥</text><input v-model="budgetText" :disabled="!canEdit || saving" type="digit" placeholder="例如 1500" /></view>
      <text class="hint">包括门票、当地交通和餐饮；不含住宿、往返常住地的大交通和购物。</text>
    </view>

    <view class="card">
      <view class="card-title"><view class="number">2</view><view><text>选择旅行节奏 *</text><text>AI 会据此控制每天节点数量和休息时间</text></view></view>
      <view class="choice-row">
        <button v-for="item in paceOptions" :key="item.value" :disabled="!canEdit || saving" :class="form.pace === item.value && 'selected'" @click="form.pace=item.value"><text>{{ item.icon }}</text><text>{{ item.label }}</text><text>{{ item.tip }}</text></button>
      </view>
      <text class="label">单次连续步行最多接受多少分钟？</text>
      <view class="walk"><slider :value="form.walking_limit_minutes ?? 60" :disabled="!canEdit || saving" min="0" :max="Math.max(180, Math.ceil((form.walking_limit_minutes ?? 0) / 10) * 10)" step="10" activeColor="#3fa866" @change="onWalkingChange" /><text>{{ form.walking_limit_minutes === null ? '未设上限' : `${form.walking_limit_minutes} 分钟` }}</text></view>
    </view>

    <view class="card availability-card">
      <view class="card-title"><view class="number">3</view><view><text>可参与时间与无障碍需求</text><text>选填 · 按旅行当地时间填写</text></view></view>
      <view v-for="field in availabilityFields" :key="field.key" class="availability-bound">
        <view class="availability-heading">
          <text>{{ field.label }}</text>
          <button v-if="field.value.date && canEdit" :id="`availability-${field.key}-clear`" class="availability-clear" :disabled="saving" @click="clearAvailability(field.value)">清除</button>
        </view>
        <view class="availability-pickers">
          <picker :id="`availability-${field.key}-date`" mode="date" :value="field.value.date || field.initial.date" :disabled="!canEdit || saving" @change="changeAvailability(field, 'date', $event)">
            <view>{{ field.value.date || '选择日期' }}</view>
          </picker>
          <picker :id="`availability-${field.key}-time`" mode="time" :value="field.value.time || field.initial.time" :disabled="!canEdit || saving" @change="changeAvailability(field, 'time', $event)">
            <view>{{ field.value.time || '选择时间' }}</view>
          </picker>
        </view>
      </view>
      <text class="hint">可以只填一项。留空的一端按旅行的集合或解散时间安排。</text>
      <text class="label">无障碍需求</text>
      <textarea id="accessibility-needs" v-model="accessibilityNeeds" :disabled="!canEdit || saving" :maxlength="-1" placeholder="例如：使用轮椅，需要无台阶入口或电梯。" />
    </view>

    <view class="card">
      <view class="card-title"><view class="number">4</view><view><text>兴趣与地点偏好</text><text>必去和明确避开请分开填写</text></view></view>
      <text class="label">我感兴趣的体验（可多选）</text>
      <view class="chips"><button v-for="item in interestOptions" :key="item" :disabled="!canEdit || saving" :class="form.interests.includes(item) && 'selected'" @click="toggle(item, form.interests)">{{ item }}</button></view>
      <text class="label">必去景点或必须安排的体验</text>
      <input v-model="mustVisitText" :disabled="!canEdit || saving" placeholder="多个项目请用空格或逗号分隔" />
      <text class="label">不想去或需要避开的内容</text>
      <input v-model="avoidText" :disabled="!canEdit || saving" placeholder="例如：高空项目 排队过久" />
    </view>

    <view class="card">
      <view class="card-title"><view class="number">5</view><view><text>饮食习惯</text><text>选择标签，也可以用自己的话具体说明</text></view></view>
      <view class="chips"><button v-for="item in dietaryOptions" :key="item" :disabled="!canEdit || saving" :class="form.dietary_restrictions.includes(item) && 'selected'" @click="toggleDietary(item)">{{ item }}</button></view>
      <textarea v-model="form.dietary_note" :disabled="!canEdit || saving" maxlength="300" placeholder="例如：不吃动物内脏，早餐习惯清淡，希望每天能安排一次当地特色餐。" />
    </view>

    <view class="card">
      <view class="card-title"><view class="number">6</view><view><text>补充说明</text><text>用自然语言告诉 AI 其他没有覆盖到的需求</text></view></view>
      <textarea v-model="form.note" :disabled="!canEdit || saving" maxlength="500" placeholder="例如：第二天下午想留一点自由活动时间；如果下雨优先安排室内。" />
    </view>

    <view v-if="canEdit" :class="['actions', submitted && 'resubmit']"><button v-if="!submitted" class="draft" :loading="saving" :disabled="saving" @click="save(false)">保存草稿</button><button class="submit" :loading="saving" :disabled="saving" @click="save(true)">{{ submitted ? '确认修改并提交' : '确认并提交' }}</button></view>
    <text v-if="canEdit" class="footer-tip">V1 开始生成前可以修改；发起人开始规划后将锁定本次原始需求。</text>
  </view>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { onHide, onLoad, onShow, onUnload } from '@dcloudio/uni-app'
import { ensureLogin } from '../../services/modules/auth'
import { preferenceApi } from '../../services/modules/preferences'
import { tripApi } from '../../services/modules/trips'
import { canCollectPreferences } from '../../services/planning-status'
import type { TripStatus } from '../../types/trip'

type Pace = 'relaxed' | 'balanced' | 'packed'
type LocalTime = { date: string; time: string }
type AvailabilityField = { key: string; label: string; value: LocalTime; initial: LocalTime }
const tripId = ref('')
const saving = ref(false)
const submitted = ref(false)
const formReady = ref(false)
const statusReady = ref(false)
const statusError = ref('')
const tripStatus = ref<TripStatus | null>(null)
const canEdit = computed(() => formReady.value && statusReady.value && tripStatus.value !== null && canCollectPreferences(tripStatus.value))
let statusTimer: ReturnType<typeof setInterval> | null = null
let checkingStatus = false
let visible = false
const budgetText = ref('')
const mustVisitText = ref('')
const avoidText = ref('')
const accessibilityNeeds = ref('')
const availableFrom = reactive<LocalTime>({ date: '', time: '' })
const availableUntil = reactive<LocalTime>({ date: '', time: '' })
const availabilityFields = reactive<AvailabilityField[]>([
  { key: 'from', label: '最早能参加', value: availableFrom, initial: { date: '', time: '09:00' } },
  { key: 'until', label: '最晚需离开', value: availableUntil, initial: { date: '', time: '18:00' } },
])
const interestOptions = ['自然风景','历史文化','博物馆','摄影打卡','美食','购物','亲子','夜游']
const noDietaryRestrictions = '无特殊要求'
const dietaryOptions = [noDietaryRestrictions,'素食','清真','不吃辣','海鲜过敏','花生过敏']
const paceOptions: { value: Pace; label: string; tip: string; icon: string }[] = [
  { value: 'relaxed', label: '轻松', tip: '留足休息', icon: '☕' },
  { value: 'balanced', label: '适中', tip: '游览与休息平衡', icon: '◐' },
  { value: 'packed', label: '充实', tip: '尽量多体验', icon: '↗' },
]
const form = reactive({
  pace: undefined as Pace | undefined,
  interests: [] as string[],
  walking_limit_minutes: 60 as number | null,
  dietary_restrictions: [] as string[],
  dietary_note: '',
  note: '',
})
const completion = computed(() => {
  const required = [Number(budgetText.value) > 0, form.pace]
  return Math.round((required.filter(Boolean).length / required.length) * 100)
})

function splitList(value: string) {
  return [...new Set(value.split(/[\s,，、]+/).map((item) => item.trim()).filter(Boolean))]
}
function toggle(item: string, target: string[]) {
  if (!canEdit.value || saving.value) return
  const index = target.indexOf(item)
  if (index >= 0) target.splice(index, 1)
  else target.push(item)
}
function dietaryTags(values: string[]) {
  const tags = [...new Set(values.map((value) => value.trim()).filter(Boolean))]
  const specific = tags.filter((tag) => tag !== noDietaryRestrictions)
  return specific.length ? specific : tags
}
function toggleDietary(item: string) {
  if (!canEdit.value || saving.value) return
  const tags = form.dietary_restrictions
  if (tags.includes(item)) {
    form.dietary_restrictions = tags.filter((tag) => tag !== item)
  } else if (item === noDietaryRestrictions) {
    form.dietary_restrictions = [item]
  } else {
    form.dietary_restrictions = dietaryTags([...tags, item])
  }
}
function onWalkingChange(event: { detail: { value: number } }) {
  if (!canEdit.value || saving.value) return
  form.walking_limit_minutes = Number(event.detail.value)
}
function loadAvailability(target: LocalTime, value: string | null | undefined) {
  target.date = value?.slice(0, 10) || ''
  target.time = value?.slice(11, 16) || ''
}
function changeAvailability(field: AvailabilityField, part: keyof LocalTime, event: { detail: { value: string } }) {
  if (!canEdit.value || saving.value) return
  const selected = event.detail.value
  if (part === 'date') {
    field.value.date = selected
    field.value.time ||= field.initial.time
  } else {
    field.value.date ||= field.initial.date
    field.value.time = selected
  }
}
function clearAvailability(value: LocalTime) {
  if (canEdit.value && !saving.value) loadAvailability(value, null)
}
function availabilityValue(value: LocalTime) {
  return value.date && value.time ? `${value.date} ${value.time}` : null
}
function applyTemplate() {
  if (!canEdit.value || saving.value) return
  const template = uni.getStorageSync('preferenceTemplate')
  if (!template) { uni.showToast({ title: '请先在“我的”页面设置模版', icon: 'none' }); return }
  Object.assign(form, template.form || {})
  form.dietary_restrictions = dietaryTags(form.dietary_restrictions || [])
  budgetText.value = template.budgetText || ''
  mustVisitText.value = template.mustVisitText || ''
  avoidText.value = template.avoidText || ''
  uni.showToast({ title: '已导入模版', icon: 'success' })
}
async function refreshStatus() {
  if (!tripId.value || checkingStatus) return
  checkingStatus = true
  try {
    const trip = await tripApi.get(tripId.value)
    if (!visible) return
    tripStatus.value = trip.status
    statusReady.value = true
    statusError.value = ''
  } catch (error) {
    if (!visible) return
    statusReady.value = false
    statusError.value = error instanceof Error ? error.message : '暂时无法确认需求是否仍可修改'
  } finally {
    checkingStatus = false
  }
}

async function save(confirmSubmission: boolean) {
  if (saving.value) return
  if (!canEdit.value) {
    uni.showToast({ title: '当前阶段不能修改需求，请刷新状态', icon: 'none' })
    return
  }
  if ((confirmSubmission || submitted.value) && completion.value < 100) {
    uni.showToast({ title: '请先完成预算和旅行节奏', icon: 'none' })
    return
  }
  const from = availabilityValue(availableFrom)
  const until = availabilityValue(availableUntil)
  if (from && until && until <= from) {
    uni.showToast({ title: '最晚离开时间须晚于最早参加时间', icon: 'none' })
    return
  }
  saving.value = true
  try {
    const saved = await preferenceApi.saveMine(tripId.value, {
      ...form,
      budget: budgetText.value ? Number(budgetText.value) : undefined,
      must_visit: splitList(mustVisitText.value),
      avoid: splitList(avoidText.value),
      available_from: from,
      available_until: until,
      accessibility_needs: accessibilityNeeds.value.trim() ? accessibilityNeeds.value : null,
      submitted: confirmSubmission || submitted.value,
    })
    const updated = submitted.value
    submitted.value = saved.submitted
    uni.showToast({ title: saved.submitted ? (updated ? '旅行需求已更新' : '旅行需求已提交') : '草稿已保存', icon: 'success' })
    if (saved.submitted) setTimeout(() => uni.navigateBack(), 450)
  } catch (error) {
    uni.showToast({ title: error instanceof Error ? error.message : '保存失败', icon: 'none' })
    await refreshStatus()
  } finally {
    saving.value = false
  }
}

async function loadPreference() {
  try {
    await ensureLogin()
    const [trip, existing] = await Promise.all([tripApi.get(tripId.value), preferenceApi.getMine(tripId.value)])
    tripStatus.value = trip.status
    statusReady.value = true
    submitted.value = Boolean(existing?.submitted)
    availabilityFields[0].initial = { date: trip.start_date, time: trip.start_time || '09:00' }
    availabilityFields[1].initial = { date: trip.end_date || trip.start_date, time: trip.end_time || '23:59' }
    loadAvailability(availableFrom, existing?.available_from)
    loadAvailability(availableUntil, existing?.available_until)
    accessibilityNeeds.value = existing?.accessibility_needs ?? ''
    form.pace = existing?.pace
    form.interests = [...(existing?.interests || [])]
    form.walking_limit_minutes = existing ? existing.walking_limit_minutes : 60
    form.dietary_restrictions = dietaryTags(existing?.dietary_restrictions || [])
    form.dietary_note = existing?.dietary_note || ''
    form.note = existing?.note || ''
    budgetText.value = existing?.budget ? String(existing.budget) : ''
    mustVisitText.value = (existing?.must_visit || []).join(' ')
    avoidText.value = (existing?.avoid || []).join(' ')
    formReady.value = true
    statusError.value = ''
  } catch (error) {
    statusError.value = error instanceof Error ? error.message : '需求读取失败'
    uni.showToast({ title: statusError.value, icon: 'none' })
  }
}
function retryRead() {
  if (formReady.value) void refreshStatus()
  else void loadPreference()
}
onLoad(async (options) => {
  tripId.value = String(options?.tripId || '')
  await loadPreference()
})

onShow(() => {
  visible = true
  if (statusReady.value) void refreshStatus()
  if (!statusTimer) statusTimer = setInterval(() => { if (formReady.value) void refreshStatus() }, 5000)
})
function stopStatusChecks() {
  visible = false
  if (statusTimer) clearInterval(statusTimer)
  statusTimer = null
}
onHide(stopStatusChecks)
onUnload(stopStatusChecks)
</script>

<style scoped>
.page{min-height:100vh;padding:28rpx 30rpx calc(55rpx + env(safe-area-inset-bottom));background:linear-gradient(180deg,#eaf7e5,#f8fbf6 500rpx);color:#1c2b22}.intro{padding:20rpx 8rpx 28rpx}.kicker{display:block;font-size:17rpx;letter-spacing:3rpx;color:#3b9560}.title{display:block;font-size:42rpx;font-weight:900;margin-top:10rpx}.subtitle{display:block;font-size:20rpx;line-height:1.6;color:#78847c;margin-top:10rpx}.progress{height:10rpx;margin-top:23rpx;border-radius:99rpx;background:#dfe9dd;overflow:hidden}.progress view{height:100%;border-radius:99rpx;background:#3fa866;transition:.25s}.progress-text{display:block;text-align:right;font-size:16rpx;color:#779080;margin-top:7rpx}.card{padding:30rpx;margin-bottom:20rpx;border-radius:38rpx;background:white;border:1rpx solid #e1eadf;box-shadow:0 13rpx 36rpx rgba(43,81,51,.07)}.card.hard{border-top:7rpx solid #3fa866}.card-title{display:flex;align-items:center;gap:15rpx;margin-bottom:24rpx}.card-title .number{width:50rpx;height:50rpx;border-radius:17rpx;background:#dff1d9;color:#2b7f4d;display:flex;align-items:center;justify-content:center;font-weight:900}.card-title>view:last-child text:first-child{display:block;font-size:26rpx;font-weight:850}.card-title>view:last-child text:last-child{display:block;font-size:17rpx;color:#8a958d;margin-top:4rpx}.label{display:block;font-size:20rpx;font-weight:750;margin:23rpx 3rpx 10rpx}.card input,.card textarea{width:100%;box-sizing:border-box;margin-top:10rpx;padding:0 20rpx;border-radius:21rpx;background:#f5f9f3;border:2rpx solid #e0e9de;font-size:21rpx}.card input{height:76rpx}.card textarea{height:140rpx;padding-top:20rpx}.money{display:flex;align-items:center;border-radius:21rpx;background:#f5f9f3;border:2rpx solid #e0e9de;padding-left:20rpx}.money text{font-size:27rpx;font-weight:900;color:#2e8050}.money input{border:0;margin:0}.hint{display:block;font-size:17rpx;line-height:1.5;color:#8b958e;margin-top:9rpx}.walk{display:grid;grid-template-columns:1fr 110rpx;align-items:center}.walk text{font-size:19rpx;color:#2f8050;font-weight:800}.choice-row{display:grid;grid-template-columns:repeat(3,1fr);gap:10rpx}.choice-row button{margin:0;padding:18rpx 5rpx;border-radius:22rpx;background:#f0f4ee;color:#68766d;line-height:1.25}.choice-row button text{display:block}.choice-row button text:first-child{font-size:28rpx}.choice-row button text:nth-child(2){font-size:21rpx;font-weight:850;margin-top:6rpx}.choice-row button text:last-child{font-size:14rpx;margin-top:5rpx}.choice-row button.selected{background:#214b35;color:white}.chips{display:flex;flex-wrap:wrap;gap:10rpx}.chips button{width:auto;margin:0;padding:12rpx 18rpx;border-radius:99rpx;background:#f0f5ee;color:#59675e;font-size:19rpx;border:2rpx solid transparent}.chips button.selected{background:#e0f3dc;border-color:#63ad77;color:#267448;font-weight:800}.actions{display:grid;grid-template-columns:.8fr 1.2fr;gap:13rpx}.actions button{height:90rpx;margin:0;border-radius:27rpx;font-size:23rpx;font-weight:850}.draft{background:#e7f1e4;color:#315e42}.submit{background:#214b35;color:white;box-shadow:0 16rpx 30rpx rgba(33,75,53,.18)}.footer-tip{display:block;text-align:center;margin-top:17rpx;font-size:17rpx;color:#849087}
.title-row{display:flex;align-items:center;justify-content:space-between;gap:18rpx}.title-row .title{flex:1}.title-row button{width:auto;flex:0 0 auto;margin:10rpx 0 0;padding:11rpx 18rpx;border-radius:18rpx;background:#dff1da;color:#28784a;font-size:18rpx;font-weight:800;line-height:1.4}.locked{display:block;margin-top:20rpx;padding:16rpx;border-radius:18rpx;background:#e3f2df;color:#28784a;font-size:19rpx;font-weight:800}.label b{color:#df554e}.locked-page .card input,.locked-page .card textarea,.locked-page .card button,.locked-page .card slider{pointer-events:none;opacity:.76}.actions button{display:flex!important;align-items:center;justify-content:center;line-height:1.2!important;padding:0!important}
.actions.resubmit{grid-template-columns:1fr}.status-retry{margin-top:16rpx;background:#dff1da;color:#28784a;font-size:22rpx;border-radius:18rpx}
.availability-bound { margin-top: 22rpx; }
.availability-heading { display: flex; align-items: center; justify-content: space-between; gap: 12rpx; font-size: 20rpx; font-weight: 750; }
.availability-clear { margin: 0; padding: 4rpx 12rpx; color: #526958; background: #f0f5ee; border-radius: 12rpx; font-size: 18rpx; line-height: 1.6; }
.availability-pickers { display: grid; grid-template-columns: 1.35fr 1fr; gap: 12rpx; margin-top: 10rpx; }
.availability-pickers picker { min-width: 0; }
.availability-pickers view { padding: 20rpx; border: 2rpx solid #e0e9de; border-radius: 21rpx; background: #f5f9f3; font-size: 21rpx; }
</style>
