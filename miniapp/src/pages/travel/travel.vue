<template>
  <view class="page">
    <AppHeader title="" />
    <view class="content">
    <view class="header">
      <view><text class="eyebrow">MY JOURNEYS</text><text class="title">我的旅行</text><text class="subtitle">所有参与和发起的旅行都在这里</text></view>
      <button class="add-button" @click="openCreate"><text>＋</text></button>
    </view>

    <view class="search"><text>⌕</text><input v-model="keyword" placeholder="搜索旅行名称或城市" /><button v-if="keyword" @click="keyword=''">×</button></view>

    <view class="summary">
      <view><text>{{ trips.length }}</text><text>全部旅行</text></view>
      <view><text>{{ allGroups.ongoing.length }}</text><text>正在进行</text></view>
      <view><text>{{ allGroups.upcoming.length }}</text><text>即将到来</text></view>
    </view>
    <text v-if="query && !loading" class="search-result-count">搜索结果 {{ visibleCount }} 场</text>

    <template v-for="group in groups" :key="group.key">
      <view v-if="groupedTrips[group.key].length" class="section">
        <view class="section-head"><view><text :class="['status-dot', group.key]" />{{ group.label }}</view><text>{{ groupedTrips[group.key].length }} 场</text></view>
        <view v-for="trip in groupedTrips[group.key]" :key="trip.id" :class="['trip-card', group.key]" @click="openTrip(trip.id)">
          <view class="trip-top">
            <view><text class="trip-state">{{ trip.dissolved ? '已解散' : group.badge }}</text><text v-if="trip.progressText" class="progress-state">{{ trip.progressText }}</text><text class="trip-title">{{ trip.title }}</text></view>
            <view v-if="trip.canDelete" class="delete-area">
              <button class="trash-button" @tap.stop="archiveTrip(trip)" aria-label="删除旅行"><view class="trash-lid" /><view class="trash-body" /></button>
              <text v-if="trip.dissolved">已被解散，可删除</text>
            </view>
            <view v-else-if="trip.canDissolve" class="delete-area">
              <button class="dissolve-button" @tap.stop="dissolveTrip(trip)">解散</button>
            </view>
          </view>
          <text class="trip-date">📅 {{ trip.dateText }}</text>
          <view class="cities"><text v-for="city in trip.cities" :key="city">{{ city }}</text></view>
          <view class="trip-bottom">
            <view class="avatars">
              <view v-for="member in trip.members.slice(0, 3)" :key="member.id">
                <image v-if="member.avatar" :src="resolveAssetUrl(member.avatar)" mode="aspectFill" />
                <text v-else>{{ member.nickname.slice(0, 1) }}</text>
              </view>
            </view>
            <text>{{ trip.memberText }}</text>
            <text class="trip-action" @tap.stop="openTrip(trip.id, trip.destination)">{{ trip.actionText }}</text>
          </view>
        </view>
      </view>
    </template>

    <view v-if="!loading && !visibleCount" class="empty"><text>⌕</text><text>{{ query ? '没有找到相关旅行' : '还没有加入旅行' }}</text><text>{{ query ? '换个名称或城市试试' : '点击右上角加号，开始第一段旅程' }}</text></view>
    </view>
  </view>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { onHide, onShow, onUnload } from '@dcloudio/uni-app'
import AppHeader from '../../components/AppHeader.vue'
import { resolveAssetUrl } from '../../services/request'
import { ensureLogin } from '../../services/modules/auth'
import { tripApi } from '../../services/modules/trips'
import { describeTripProgress } from '../../services/trip-progress'
import type { Member, TripListItem } from '../../types/trip'

type GroupKey = 'ongoing' | 'upcoming' | 'ended'
interface TravelCard {
  id: string
  title: string
  dateText: string
  cities: string[]
  memberText: string
  actionText: string
  progressText: string
  destination: string
  group: GroupKey
  members: Member[]
  canDelete: boolean
  dissolved: boolean
  canDissolve: boolean
}

const keyword = ref('')
const trips = ref<TravelCard[]>([])
const loading = ref(false)
const currentUserId = ref('')
let refreshTimer: ReturnType<typeof setInterval> | null = null
const groups: Array<{ key: GroupKey; label: string; badge: string }> = [
  { key: 'ongoing', label: '正在进行', badge: '进行中' },
  { key: 'upcoming', label: '即将到来', badge: '待出发' },
  { key: 'ended', label: '已结束', badge: '已完成' },
]

function groupTrips(items: TravelCard[]): Record<GroupKey, TravelCard[]> {
  return {
    ongoing: items.filter((trip) => trip.group === 'ongoing'),
    upcoming: items.filter((trip) => trip.group === 'upcoming'),
    ended: items.filter((trip) => trip.group === 'ended'),
  }
}

const query = computed(() => keyword.value.trim().toLowerCase())
const filteredTrips = computed(() => query.value
  ? trips.value.filter((trip) => `${trip.title} ${trip.cities.join(' ')}`.toLowerCase().includes(query.value))
  : trips.value)
const allGroups = computed(() => groupTrips(trips.value))
const groupedTrips = computed(() => query.value ? groupTrips(filteredTrips.value) : allGroups.value)
const visibleCount = computed(() => filteredTrips.value.length)

function openCreate() {
  uni.navigateTo({ url: '/pages/create/create' })
}

function openTrip(tripId: string, destination = 'room') {
  uni.setStorageSync('currentTripId', tripId)
  uni.navigateTo({ url: `/pages/${destination}/${destination}?tripId=${encodeURIComponent(tripId)}` })
}

function archiveTrip(trip: TravelCard) {
  uni.showModal({
    title: '删除这条旅行记录？',
    content: '记录会进入回收站，14天内可以恢复；不会影响其他成员。',
    confirmText: '删除',
    success: async (result) => {
      if (!result.confirm) return
      try {
        await tripApi.archive(trip.id)
        trips.value = trips.value.filter((item) => item.id !== trip.id)
        uni.showToast({ title: '已移到回收站', icon: 'success' })
      } catch (error) {
        uni.showToast({ title: error instanceof Error ? error.message : '移除失败', icon: 'none' })
      }
    },
    fail: () => uni.showToast({ title: '无法打开确认窗口，请重试', icon: 'none' }),
  })
}

function dissolveTrip(trip: TravelCard) {
  uni.showModal({
    title: '确定解散旅行小队？',
    content: '解散会立即中断需求收集和AI规划。所有成员仍可查看记录，并各自决定是否删除。',
    confirmText: '确认解散',
    confirmColor: '#9b5d55',
    success: async (result) => {
      if (!result.confirm) return
      try {
        const updated = await tripApi.dissolve(trip.id)
        trips.value = trips.value.map((item) => item.id === trip.id ? toTravelCard(updated) : item)
        uni.showToast({ title: '旅行已解散', icon: 'success' })
      } catch (error) { uni.showToast({ title: error instanceof Error ? error.message : '解散失败', icon: 'none' }) }
    },
  })
}

function toTravelCard(trip: TripListItem): TravelCard {
  const now = Date.now()
  const startAt = new Date(`${trip.start_date}T${trip.start_time}:00`).getTime()
  const endAt = new Date(`${trip.end_date || trip.start_date}T${trip.end_time || '23:59'}:00`).getTime()
  const dissolved = trip.status === 'dissolved'
  const group: GroupKey = dissolved || endAt < now ? 'ended' : startAt > now ? 'upcoming' : 'ongoing'
  const progress = describeTripProgress(trip)
  return {
    id: trip.id,
    title: trip.title,
    dateText: `${trip.start_date} ${trip.start_time} — ${trip.end_date || ''} ${trip.end_time || ''}`,
    cities: trip.cities.map((stop) => stop.city),
    memberText: `${trip.members.length} 位成员`,
    actionText: progress.action,
    progressText: progress.label,
    destination: progress.destination,
    group,
    members: trip.members,
    canDelete: dissolved || endAt < now,
    dissolved,
    canDissolve: !dissolved && endAt >= now && trip.organizer_id === currentUserId.value,
  }
}

async function loadTrips(showLoading = false) {
  if (showLoading) loading.value = true
  try {
    currentUserId.value = (await ensureLogin()).id
    trips.value = (await tripApi.list()).map(toTravelCard)
  } catch (error) {
    if (showLoading) { trips.value = []; uni.showToast({ title: error instanceof Error ? error.message : '旅行列表加载失败', icon: 'none' }) }
  } finally {
    if (showLoading) loading.value = false
  }
}
function stopRefreshing(){if(refreshTimer)clearInterval(refreshTimer);refreshTimer=null}
function handleMembershipUpdate(activeIds: string[]){const allowed=new Set(activeIds);trips.value=trips.value.filter((trip)=>allowed.has(trip.id))}
onMounted(()=>uni.$on('membership-trips-updated',handleMembershipUpdate))
onUnmounted(()=>uni.$off('membership-trips-updated',handleMembershipUpdate))
onShow(async () => {
  await loadTrips(true)
  stopRefreshing(); refreshTimer=setInterval(()=>loadTrips(false),5000)
})
onHide(stopRefreshing)
onUnload(stopRefreshing)
</script>

<style scoped>
.page{min-height:100vh;background:linear-gradient(180deg,#eaf7e5,#f8fbf6 520rpx,#f5f8f3);color:#1e2c23}.content{padding:8rpx 30rpx 60rpx}.header{display:flex;align-items:center;justify-content:space-between}.eyebrow{display:block;font-size:17rpx;letter-spacing:3rpx;color:#4c9863}.title{display:block;font-size:48rpx;font-weight:900;margin-top:5rpx}.subtitle{display:block;font-size:20rpx;color:#7f8b83;margin-top:7rpx}.add-button{width:74rpx;height:74rpx;margin:0;border-radius:26rpx;background:#214b35;color:white;font-size:39rpx;line-height:74rpx;box-shadow:0 13rpx 28rpx rgba(33,75,53,.2)}.search{height:82rpx;margin-top:30rpx;display:flex;align-items:center;gap:13rpx;padding:0 22rpx;border-radius:27rpx;background:white;border:1rpx solid #e1eadf;box-shadow:0 10rpx 28rpx rgba(44,79,53,.07)}.search>text{font-size:31rpx;color:#6d8373}.search input{flex:1;font-size:22rpx}.search button{width:45rpx;height:45rpx;margin:0;padding:0;border-radius:50%;background:#eaf2e7;color:#718078;line-height:45rpx}.summary{display:grid;grid-template-columns:repeat(3,1fr);gap:12rpx;margin-top:18rpx}.summary view{padding:18rpx 10rpx;border-radius:25rpx;background:rgba(255,255,255,.74);text-align:center;border:1rpx solid #e7eee4}.summary text:first-child{display:block;font-size:29rpx;font-weight:900;color:#2f8050}.summary text:last-child{display:block;font-size:16rpx;color:#859088;margin-top:3rpx}.section{margin-top:30rpx}.section-head{display:flex;align-items:center;justify-content:space-between;padding:0 5rpx 12rpx;font-size:19rpx;color:#879188}.section-head view{display:flex;align-items:center;font-size:28rpx;font-weight:850;color:#26352c}.status-dot{width:14rpx;height:14rpx;border-radius:50%;margin-right:11rpx}.status-dot.ongoing{background:#3fa866;box-shadow:0 0 0 7rpx rgba(63,168,102,.12)}.status-dot.upcoming{background:#e9a44e;box-shadow:0 0 0 7rpx rgba(233,164,78,.12)}.status-dot.ended{background:#9aa69e;box-shadow:0 0 0 7rpx rgba(154,166,158,.12)}.trip-card{padding:28rpx;margin-bottom:17rpx;border-radius:38rpx;background:white;border:1rpx solid #e2eae0;box-shadow:0 14rpx 38rpx rgba(43,78,52,.08)}.trip-card.ongoing{background:linear-gradient(145deg,#edf8e9,#fff)}.trip-card.ended{opacity:.82}.trip-top{display:flex;justify-content:space-between;align-items:flex-start}.trip-state{display:inline-flex;padding:7rpx 12rpx;border-radius:99rpx;background:#ddf1da;color:#2c7f4d;font-size:16rpx;font-weight:800}.upcoming .trip-state{background:#fff0dc;color:#a56b23}.ended .trip-state{background:#edf0ed;color:#727d76}.trip-title{display:block;font-size:30rpx;font-weight:900;margin-top:12rpx}.chevron{font-size:46rpx;color:#789080}.trip-date{display:block;font-size:20rpx;color:#748078;margin-top:14rpx}.cities{display:flex;flex-wrap:wrap;gap:9rpx;margin-top:17rpx}.cities text{padding:8rpx 13rpx;border-radius:99rpx;background:#edf4eb;color:#45604e;font-size:18rpx}.trip-bottom{display:flex;align-items:center;margin-top:21rpx;padding-top:18rpx;border-top:1rpx solid #edf1ec;color:#7d8981;font-size:18rpx}.trip-bottom>text:last-child{margin-left:auto;color:#2e8050;font-weight:800}.avatars{display:flex;margin-right:12rpx}.avatars text{width:38rpx;height:38rpx;margin-right:-8rpx;border:3rpx solid white;border-radius:50%;background:#e5efe2;display:flex;align-items:center;justify-content:center;font-size:19rpx}.empty{padding:90rpx 20rpx;text-align:center;color:#8b968e}.empty text{display:block}.empty text:first-child{font-size:58rpx}.empty text:nth-child(2){font-size:26rpx;font-weight:800;color:#536158;margin-top:14rpx}.empty text:last-child{font-size:19rpx;margin-top:7rpx}
.add-button{padding:0;display:flex;align-items:center;justify-content:center;line-height:1}
.add-button::after{border:0}
.add-button text{display:block;font-size:40rpx;font-weight:400;line-height:1;transform:translateY(-1rpx)}
.progress-state{display:inline-flex;margin-left:10rpx;padding:8rpx 13rpx;border-radius:99rpx;background:#eaf4e8;color:#355e46;font-size:20rpx;font-weight:750}
.search-result-count{display:block;margin:22rpx 5rpx 0;color:#5c6e62;font-size:22rpx}
/* 真机可读性：在不改变信息层级的前提下整体放大正文与操作文字。 */
.content{padding-left:34rpx;padding-right:34rpx}.eyebrow{font-size:20rpx}.title{font-size:54rpx}.subtitle{font-size:24rpx;line-height:1.5}.add-button{width:82rpx;height:82rpx;line-height:82rpx;font-size:46rpx}.search{height:94rpx;padding:0 26rpx}.search>text{font-size:35rpx}.search input{font-size:25rpx}.summary view{padding:22rpx 10rpx}.summary text:first-child{font-size:34rpx}.summary text:last-child{font-size:20rpx}.section-head{font-size:22rpx}.section-head view{font-size:32rpx}.trip-card{padding:32rpx}.trip-state{font-size:20rpx;padding:8rpx 15rpx}.trip-title{font-size:35rpx;line-height:1.35}.trip-date{font-size:24rpx;line-height:1.5}.cities text{font-size:22rpx;padding:9rpx 15rpx}.trip-bottom{font-size:22rpx;gap:8rpx}.avatars view{width:48rpx;height:48rpx;margin-right:-9rpx;border:3rpx solid white;border-radius:50%;background:#e5efe2;display:flex;align-items:center;justify-content:center;overflow:hidden}.avatars image{width:100%;height:100%}.avatars text{font-size:22rpx}.trip-action{margin-left:auto;color:#2e8050;font-weight:800}.delete-area{display:flex;flex-direction:column;align-items:flex-end;gap:5rpx;max-width:150rpx}.delete-area>text{font-size:18rpx;line-height:1.3;color:#9aa29d;text-align:right}.trash-button,.dissolve-button{width:62rpx;height:58rpx;margin:0;padding:0;border-radius:19rpx;background:#edf0ed;color:#737d76;display:flex;align-items:center;justify-content:center}.trash-button{flex-direction:column}.dissolve-button{width:78rpx;font-size:20rpx;font-weight:750;line-height:1}.trash-lid{width:25rpx;height:5rpx;border-radius:3rpx;background:#7d8780;margin-bottom:3rpx;position:relative}.trash-lid::before{content:'';position:absolute;width:11rpx;height:4rpx;border-radius:3rpx 3rpx 0 0;background:#7d8780;left:7rpx;top:-5rpx}.trash-body{width:20rpx;height:23rpx;border:4rpx solid #7d8780;border-top:0;border-radius:0 0 5rpx 5rpx}.empty text:nth-child(2){font-size:30rpx}.empty text:last-child{font-size:22rpx}
</style>
