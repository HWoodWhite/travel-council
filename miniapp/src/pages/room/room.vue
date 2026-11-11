<template>
  <view class="page">
    <view v-if="loading" class="state">正在读取旅行房间…</view>
    <view v-else-if="error" class="state error"><text>{{ error }}</text><button @click="loadTrip()">重新连接</button></view>
    <template v-else-if="trip">
      <view class="intro"><text class="label">TRIP ROOM</text><text class="title">{{ trip.title }}</text><text class="meta">{{ trip.days }} 天 · {{ trip.start_date }} {{ trip.start_time }} — {{ trip.end_date }} {{ trip.end_time }}</text></view>

      <view class="card route-card">
        <view class="card-head"><text>想去的城市</text><text class="badge">顺序待规划</text></view>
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
        <view v-if="myMember?.role === 'organizer' && joinRequests.length" class="join-requests">
          <text class="request-heading">等待审批的重新加入申请</text>
          <view v-for="request in joinRequests" :key="request.user_id" class="request-row"><text>{{ request.nickname }}</text><view><button @click="reviewRequest(request.user_id,false)">拒绝</button><button class="approve" @click="reviewRequest(request.user_id,true)">同意</button></view></view>
        </view>
        <view v-for="member in trip.members" :key="member.id" class="member-row">
          <view class="avatar">
            <image v-if="isImageAvatar(member.avatar)" :src="resolveAssetUrl(member.avatar)" mode="aspectFill" />
            <text v-else>{{ avatarFallback(member.nickname, member.avatar) }}</text>
          </view>
          <view class="member-copy"><view><text class="member-name">{{ member.nickname }}</text><text v-if="member.role === 'organizer'" class="role-tag">发起人</text></view><text :class="['status',member.submitted?'done':'waiting']">{{ member.submitted ? '需求已提交' : '等待填写需求' }}</text></view>
          <button v-if="canManage && member.role !== 'organizer'" class="kick" @click="kickMember(member.id, member.nickname)">踢出</button>
        </view>
        <view v-if="myMember?.submitted" class="preference-submitted"><text>✓</text><text>您的旅行需求已提交，请等候发起人进入下一阶段</text></view>
        <button v-else class="preference-button" @click="openPreference">填写我的旅行需求</button>
        <text class="sync-tip">成员状态每 5 秒自动同步，也可以下拉刷新</text>
      </view>

      <view class="developer-note">成员分别填写自己的需求；这里只展示完成状态，具体内容由系统统一整理。</view>
      <button v-if="canManage" class="primary" :loading="generating" @click="generate">{{ generating ? 'AI 正在生成…' : '让 AI 生成完整行程' }}</button>
      <view v-if="trip.status === 'dissolved'" class="dissolved-note">该旅行已被发起人解散。成员可在“旅行”页面将记录移入回收站。</view>
    </template>
  </view>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { onHide, onLoad, onPullDownRefresh, onShareAppMessage, onShow, onUnload } from '@dcloudio/uni-app'
import { api } from '../../services/api'
import { memberApi } from '../../services/modules/members'
import { planApi } from '../../services/modules/plans'
import { ensureLogin } from '../../services/modules/auth'
import { resolveAssetUrl } from '../../services/request'
import type { Trip } from '../../types/contracts'

const trip = ref<Trip | null>(null)
const loading = ref(true)
const generating = ref(false)
const error = ref('')
const tripId = ref('demo-trip')
const currentUserId = ref('')
const joinRequests = ref<Array<{ user_id: string; nickname: string; requested_at: string }>>([])
let refreshTimer: ReturnType<typeof setInterval> | null = null
let refreshInFlight = false
const myMember = computed(() => trip.value?.members.find((member) => member.id === currentUserId.value))
const canInvite = computed(() => {
  if (!trip.value || !myMember.value || trip.value.status === 'dissolved') return false
  const endAt = new Date(`${trip.value.end_date || trip.value.start_date}T${trip.value.end_time || '23:59'}:00`).getTime()
  return endAt >= Date.now()
})
const canManage = computed(() => canInvite.value && myMember.value?.role === 'organizer')

async function loadTrip(showLoading = true) {
  if (refreshInFlight) return
  refreshInFlight = true
  if (showLoading) loading.value = true
  if (showLoading) error.value = ''
  try {
    trip.value = await api.getTrip(tripId.value)
    if (trip.value.members.find((member) => member.id === currentUserId.value)?.role === 'organizer') joinRequests.value = await memberApi.joinRequests(tripId.value)
    error.value = ''
  } catch (caught) {
    const message = caught instanceof Error ? caught.message : ''
    if (message.includes('还没有加入') || message.includes('没有加入')) {
      stopRefreshing(); uni.removeStorageSync('currentTripId'); uni.showToast({ title: '你已不在这场旅行中', icon: 'none' }); setTimeout(() => uni.switchTab({ url: '/pages/travel/travel' }), 500); return
    }
    if (!trip.value || showLoading) error.value = message || '连接不到后端，请先运行 ./scripts/dev-backend.sh'
  }
  finally {
    refreshInFlight = false
    if (showLoading) loading.value = false
  }
}

function isImageAvatar(avatar: string) {
  return /^(https?:\/\/|\/|data:|wxfile:)/.test(avatar || '')
}

function avatarFallback(nickname: string, avatar: string) {
  return nickname?.trim().slice(0, 1) || '旅'
}

function kickMember(memberId: string, nickname: string) {
  uni.showModal({ title: `踢出${nickname}？`, content: '该成员的旅行需求也会从本次旅行中移除。', success: async (result) => {
    if (!result.confirm) return
    try { trip.value = await memberApi.remove(tripId.value, memberId); uni.showToast({ title: '成员已踢出', icon: 'success' }) }
    catch (error) { uni.showToast({ title: error instanceof Error ? error.message : '操作失败', icon: 'none' }) }
  } })
}

async function reviewRequest(memberId: string, approve: boolean) {
  try { trip.value = await memberApi.reviewJoinRequest(tripId.value, memberId, approve); joinRequests.value = joinRequests.value.filter((item) => item.user_id !== memberId); uni.showToast({ title: approve ? '已同意加入' : '已拒绝申请', icon: 'success' }) }
  catch (error) { uni.showToast({ title: error instanceof Error ? error.message : '审批失败', icon: 'none' }) }
}

function startRefreshing() {
  stopRefreshing()
  refreshTimer = setInterval(() => loadTrip(false), 5000)
}

function stopRefreshing() {
  if (refreshTimer) clearInterval(refreshTimer)
  refreshTimer = null
}

function openPreference() {
  uni.navigateTo({ url: `/pages/preference/preference?tripId=${tripId.value}` })
}

async function generate() {
  const pending = trip.value?.members.filter((member) => !member.submitted) || []
  if (pending.length) {
    const confirmed = await new Promise<boolean>((resolve) => uni.showModal({ title: `还有 ${pending.length} 名成员未完成`, content: '你确定不等他们，直接开始生成吗？未提交成员的需求不会进入本次规划。', confirmText: '直接生成', success: (result) => resolve(result.confirm), fail: () => resolve(false) }))
    if (!confirmed) return
  }
  generating.value = true
  try {
    await planApi.generate(tripId.value, pending.length > 0)
    uni.navigateTo({ url: `/pages/plan/plan?tripId=${tripId.value}` })
  } catch {
    uni.showModal({ title: '生成失败', content: '请确认后端正在运行。', showCancel: false })
  } finally { generating.value = false }
}

function copyInviteCode() {
  if (!trip.value) return
  uni.setClipboardData({ data: trip.value.invite_code })
}

onShareAppMessage(() => ({
  title: `加入「${trip.value?.title || '我的旅行'}」一起规划`,
  path: `/pages/join/join?inviteCode=${trip.value?.invite_code || ''}`,
}))

onLoad((options) => {
  tripId.value = String(options?.tripId || 'demo-trip')
})

onShow(async () => {
  try { currentUserId.value = (await ensureLogin()).id } catch { /* loadTrip will show connection errors */ }
  await loadTrip(!trip.value)
  startRefreshing()
})

onHide(stopRefreshing)
onUnload(stopRefreshing)
onPullDownRefresh(async () => {
  await loadTrip(false)
  uni.stopPullDownRefresh()
})
</script>

<style scoped>
.page{min-height:100vh;padding:32rpx;background:linear-gradient(180deg,#eef8e9,#fbfdf9)}.state{padding:100rpx 30rpx;text-align:center;color:#6d786f}.state button{margin-top:30rpx;background:#20352a;color:white;border-radius:24rpx}.error{color:#b75f52}.intro{padding:18rpx 6rpx 32rpx}.label{display:block;font-size:21rpx;letter-spacing:3rpx;color:#6d786f}.title{display:block;font-size:50rpx;font-weight:800;margin-top:10rpx}.meta{display:block;color:#6d786f;font-size:25rpx;line-height:1.5;margin-top:10rpx}.card{background:white;border-radius:42rpx;padding:30rpx;margin-bottom:22rpx;box-shadow:0 14rpx 42rpx rgba(48,93,61,.09)}.route-card{background:linear-gradient(145deg,#dff2d6,#f8fcf5)}.card-head{display:flex;justify-content:space-between;align-items:center;font-size:31rpx;font-weight:800;margin-bottom:24rpx}.badge{padding:10rpx 16rpx;border-radius:99rpx;background:#dff3c9;color:#39764e;font-size:21rpx}.badge.warn{background:#fff1d9;color:#a26c22}.stop{display:flex;align-items:center;gap:20rpx;margin-top:20rpx}.index{width:76rpx;height:76rpx;border-radius:25rpx;background:#35a867;color:white;display:flex;align-items:center;justify-content:center;font-size:32rpx;font-weight:800}.stop-copy{flex:1}.stop-city{display:block;font-size:30rpx;font-weight:800}.member-row{display:flex;align-items:center;padding:16rpx 0;border-bottom:1rpx solid #edf2ea}.avatar{width:68rpx;height:68rpx;flex:0 0 auto;border-radius:50%;overflow:hidden;background:#e5f0df;display:flex;align-items:center;justify-content:center;font-size:27rpx}.avatar image{width:100%;height:100%}.member-copy{margin-left:18rpx;flex:1}.member-copy view{display:flex;align-items:center;gap:10rpx}.member-name{font-size:27rpx;font-weight:700}.role-tag{padding:5rpx 9rpx;border-radius:99rpx;background:#e2f2dd;color:#2e8150;font-size:18rpx}.status{display:block;font-size:21rpx;margin-top:5rpx}.done{color:#35a867}.waiting{color:#8b968f}.preference-button{height:76rpx;margin:23rpx 0 0;border-radius:23rpx;background:#e3f2df;color:#28784a;font-size:23rpx;font-weight:800}.sync-tip{display:block;text-align:center;margin-top:13rpx;font-size:19rpx;color:#96a099}.invite-card{background:#20352a;color:white;border-radius:42rpx;padding:30rpx;margin-bottom:22rpx;box-shadow:0 18rpx 44rpx rgba(32,53,42,.18)}.invite-label{display:block;font-size:21rpx;color:#b9ccbf}.invite-code{display:block;font-size:50rpx;letter-spacing:8rpx;font-weight:900;margin-top:6rpx}.invite-tip{display:block;font-size:21rpx;color:#b9ccbf;margin-top:5rpx}.invite-actions{display:grid;grid-template-columns:1fr 1fr;gap:14rpx;margin-top:24rpx}.invite-actions button{margin:0;border-radius:22rpx;background:#eef5eb;color:#31503d;font-size:23rpx;font-weight:800}.invite-actions button.share{background:#51a66c;color:white}.developer-note{font-size:23rpx;line-height:1.6;color:#6d786f;padding:0 10rpx 24rpx}.primary{background:#20352a;color:white;border-radius:30rpx;font-size:27rpx;font-weight:800;padding:8rpx}
.invite-actions button{height:82rpx;padding:0 20rpx;border-radius:24rpx;font-size:23rpx}.preference-button{height:92rpx;padding:0 24rpx;border-radius:28rpx;font-size:24rpx}.primary{height:92rpx;padding:0 28rpx;border-radius:28rpx;font-size:26rpx}.preference-button,.kick,.invite-actions button,.primary{display:flex;align-items:center;justify-content:center;line-height:1.2}.kick{width:82rpx;height:54rpx;flex:0 0 auto;margin:0 0 0 12rpx;padding:0;border-radius:18rpx;background:#fff0ee;color:#b9574f;font-size:18rpx;line-height:1.2}.kick::after{border:0}
.preference-submitted{min-height:92rpx;margin-top:23rpx;padding:0 24rpx;border-radius:28rpx;background:#e3f2df;color:#28784a;display:flex;align-items:center;gap:14rpx;font-size:22rpx;font-weight:800}.preference-submitted>text:first-child{width:38rpx;height:38rpx;flex:0 0 auto;border-radius:50%;background:#3fa866;color:white;display:flex;align-items:center;justify-content:center}.join-requests{margin-bottom:18rpx;padding:20rpx;border-radius:24rpx;background:#fff8e9}.request-heading{display:block;font-size:21rpx;font-weight:800;color:#8b652e;margin-bottom:10rpx}.request-row{display:flex;align-items:center;justify-content:space-between;padding:10rpx 0}.request-row>text{font-size:24rpx;font-weight:750}.request-row>view{display:flex;gap:10rpx}.request-row button{width:82rpx;height:52rpx;margin:0;padding:0;border-radius:16rpx;background:#f0e8dc;color:#756453;font-size:19rpx;display:flex;align-items:center;justify-content:center}.request-row button.approve{background:#3f9560;color:white}
.dissolved-note{padding:26rpx;border-radius:28rpx;background:#edf0ed;color:#707a73;font-size:22rpx;line-height:1.55;text-align:center}
</style>

