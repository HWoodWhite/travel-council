<template>
  <view class="page">
    <AppHeader />

    <view class="content">
      <view class="hero">
        <view class="hero-decoration one" /><view class="hero-decoration two" />
        <text class="hero-label">AI 协作式旅行规划</text>
        <text class="hero-title">一起商量，\n再一起出发。</text>
        <text class="hero-copy">说出每个人的真实需求，AI 帮你们整理、校验和解释，最终决定仍由你们完成。</text>
        <view class="hero-actions">
          <button class="primary" @click="openCreate">
            <text class="action-icon">＋</text>
            <text class="action-title">创建旅行</text>
            <text class="action-copy">设置日期、城市和成员</text>
          </button>
          <button class="secondary" @click="openJoin">
            <text class="action-icon">↗</text>
            <text class="action-title">加入小队</text>
            <text class="action-copy">输入朋友分享的邀请码</text>
          </button>
        </view>
      </view>

      <template v-if="activeTrip">
        <view class="task-card">
          <view class="section-head"><text>下一项任务</text><text class="task-badge">待处理</text></view>
          <text class="task-copy">{{ nextTaskText }}</text>
          <button @click="openCurrentTrip">去处理</button>
        </view>

        <view class="section-title"><text>正在进行</text><button @click="openTravelList">查看全部</button></view>
        <view class="trip-card" @click="openCurrentTrip">
          <view><text class="trip-badge">{{ activeTrip.status === 'confirmed' ? '已确认' : '规划中' }}</text><text class="trip-title">{{ activeTrip.title }}</text><text class="trip-date">{{ tripDateText }}</text></view>
          <text class="chevron">›</text>
          <view class="cities"><text v-for="city in activeTrip.cities" :key="city.city">{{ city.city }}</text></view>
        </view>
      </template>

      <view v-else class="first-trip">
        <view class="empty-mark"><view /><view /><view /></view>
        <text class="empty-title">快来开始你的旅行吧</text>
        <text class="empty-copy">创建一场新旅行，或者输入朋友分享的邀请码加入小队。</text>
      </view>
    </view>
  </view>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { onHide, onShow, onUnload } from '@dcloudio/uni-app'
import AppHeader from '../../components/AppHeader.vue'
import { ensureLogin } from '../../services/modules/auth'
import { tripApi } from '../../services/modules/trips'
import type { Trip } from '../../types/trip'

const activeTrip = ref<Trip | null>(null)
let refreshTimer: ReturnType<typeof setInterval> | null = null

const nextTaskText = computed(() => {
  const trip = activeTrip.value
  if (!trip) return ''
  const submitted = trip.members.filter((member) => member.submitted).length
  if (trip.status === 'collecting') return `${trip.title}正在收集成员需求，已有 ${submitted}/${trip.members.length} 人完成。`
  if (trip.status === 'ready_to_plan') return `${trip.title}的成员需求已收齐，可以开始生成行程。`
  if (trip.status === 'reviewing') return `${trip.title}有一版新行程等待查看和反馈。`
  if (trip.status === 'confirmed') return `${trip.title}已经确认，可以查看最终行程。`
  return `${trip.title}仍在规划中，点击查看最新进度。`
})

const tripDateText = computed(() => {
  const trip = activeTrip.value
  if (!trip) return ''
  return `${trip.start_date} ${trip.start_time} — ${trip.end_date || ''} ${trip.end_time || ''}`
})

const openCreate = () => uni.navigateTo({ url: '/pages/create/create' })
const openJoin = () => uni.navigateTo({ url: '/pages/join/join' })
const openTravelList = () => uni.switchTab({ url: '/pages/travel/travel' })
const openCurrentTrip = () => {
  if (!activeTrip.value) return
  uni.setStorageSync('currentTripId', activeTrip.value.id)
  uni.navigateTo({ url: `/pages/room/room?tripId=${activeTrip.value.id}` })
}

async function refreshHome() {
  try {
    await ensureLogin()
    const trips = await tripApi.list()
    const now = Date.now()
    activeTrip.value = trips.find((trip) => {
      const endAt = new Date(`${trip.end_date || trip.start_date}T${trip.end_time || '23:59'}:00`).getTime()
      return trip.status !== 'dissolved' && endAt >= now
    }) || null
  } catch {
    activeTrip.value = null
  }
}
function stopRefreshing(){if(refreshTimer)clearInterval(refreshTimer);refreshTimer=null}
function handleMembershipUpdate(activeIds:string[]){if(activeTrip.value&&!activeIds.includes(activeTrip.value.id))activeTrip.value=null}
onMounted(()=>uni.$on('membership-trips-updated',handleMembershipUpdate))
onUnmounted(()=>uni.$off('membership-trips-updated',handleMembershipUpdate))
onShow(async () => {
  await refreshHome(); stopRefreshing(); refreshTimer=setInterval(refreshHome,5000)
})
onHide(stopRefreshing)
onUnload(stopRefreshing)
</script>

<style scoped>
.page{min-height:100vh;background:linear-gradient(180deg,#eef8e9 0,#fbfdf9 62%);color:#172b20}.content{padding:8rpx 30rpx 60rpx}.hero{position:relative;overflow:hidden;padding:42rpx 36rpx 38rpx;border-radius:50rpx;background:linear-gradient(135deg,#d9f2d3,#b9e1bf);box-shadow:0 22rpx 60rpx rgba(52,107,66,.13)}.hero-label{display:inline-flex;padding:11rpx 18rpx;border-radius:99rpx;background:rgba(255,255,255,.58);color:#27824e;font-size:18rpx;font-weight:800}.hero-title{display:block;margin-top:25rpx;font-size:52rpx;line-height:1.12;font-weight:950;letter-spacing:-1rpx}.hero-copy{display:block;position:relative;z-index:2;width:92%;margin-top:20rpx;font-size:22rpx;line-height:1.65;color:#587362}.hero-actions{position:relative;z-index:2;display:grid;grid-template-columns:1fr 1fr;gap:14rpx;margin-top:30rpx}.hero-actions button{height:82rpx;margin:0;border-radius:28rpx;font-size:25rpx;font-weight:900}.hero-actions .primary{background:#174b32;color:white}.hero-actions .secondary{background:rgba(255,255,255,.9);color:#174b32;border:2rpx solid rgba(23,75,50,.08)}.hero-decoration{position:absolute;border-radius:50%;background:rgba(255,255,255,.26)}.hero-decoration.one{width:230rpx;height:230rpx;right:-95rpx;bottom:-90rpx}.hero-decoration.two{width:62rpx;height:62rpx;right:58rpx;top:42rpx}.task-card{margin-top:24rpx;padding:29rpx 30rpx;border-radius:38rpx;background:#eff8ee;border:1rpx solid #dbeadc;box-shadow:0 13rpx 36rpx rgba(46,86,55,.07)}.section-head{display:flex;align-items:center;justify-content:space-between}.section-head>text:first-child{font-size:30rpx;font-weight:900}.task-badge{padding:8rpx 15rpx;border-radius:99rpx;background:#fff0dc;color:#a96820;font-size:17rpx;font-weight:800}.task-copy{display:block;margin-top:16rpx;font-size:21rpx;line-height:1.55;color:#6d7d72}.task-card button{width:auto;margin:20rpx 0 0;padding:6rpx 24rpx;border-radius:22rpx;background:#3aa767;color:white;font-size:19rpx;font-weight:800}.section-title{display:flex;align-items:center;justify-content:space-between;margin:35rpx 4rpx 18rpx}.section-title>text{font-size:30rpx;font-weight:900}.section-title button{width:auto;margin:0;padding:0;background:transparent;color:#32a363;font-size:20rpx}.trip-card{display:grid;grid-template-columns:1fr auto;position:relative;padding:30rpx;border-radius:38rpx;background:white;border:1rpx solid #dfe9de;box-shadow:0 15rpx 42rpx rgba(42,79,51,.08)}.trip-badge{display:inline-flex;padding:7rpx 13rpx;border-radius:99rpx;background:#dff2dc;color:#287c4b;font-size:16rpx;font-weight:800}.trip-title{display:block;margin-top:13rpx;font-size:31rpx;font-weight:900}.trip-date{display:block;margin-top:12rpx;color:#75827a;font-size:19rpx}.chevron{align-self:center;font-size:48rpx}.cities{grid-column:1/-1;display:flex;gap:12rpx;align-items:center;margin-top:22rpx}.cities text{padding:9rpx 15rpx;border-radius:99rpx;background:#edf4eb;color:#3d5b48;font-size:18rpx}.first-trip{margin-top:28rpx;padding:48rpx 30rpx;border:2rpx dashed #d6e6d5;border-radius:40rpx;background:rgba(255,255,255,.58);text-align:center}.empty-mark{height:58rpx;display:flex;justify-content:center;align-items:flex-end;gap:6rpx}.empty-mark view{width:10rpx;border-radius:99rpx;background:#72bd87;transform:rotate(28deg);transform-origin:bottom}.empty-mark view:nth-child(1){height:28rpx}.empty-mark view:nth-child(2){height:52rpx}.empty-mark view:nth-child(3){height:38rpx}.empty-title{display:block;margin-top:22rpx;font-size:28rpx;font-weight:900}.empty-copy{display:block;max-width:480rpx;margin:12rpx auto 0;color:#7a887f;font-size:20rpx;line-height:1.55}
.hero-actions{gap:16rpx}
.hero-actions button{height:174rpx;padding:22rpx;border-radius:34rpx;text-align:left;display:flex;flex-direction:column;align-items:flex-start;justify-content:flex-start}
.hero-actions .primary{background:#1b2921}
.hero-actions .secondary{background:rgba(255,255,255,.92)}
.action-icon{width:56rpx;height:56rpx;border-radius:19rpx;background:rgba(255,255,255,.14);display:flex;align-items:center;justify-content:center;font-size:34rpx;font-weight:400;line-height:1}
.secondary .action-icon{background:#dff3ca;color:#255b39}
.action-title{display:block;margin-top:17rpx;font-size:25rpx;font-weight:900;line-height:1}
.action-copy{display:block;margin-top:10rpx;font-size:17rpx;font-weight:400;line-height:1.3;color:#b9c6bd}
.secondary .action-copy{color:#78877d}
</style>
