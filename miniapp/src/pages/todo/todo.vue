<template>
  <view class="page"><AppHeader title="" /><view class="content">
    <view class="header"><view><text class="eyebrow">TO-DO</text><text class="title">我的待办</text><text class="subtitle">只展示仍有效的旅行任务</text></view><view class="count">{{ groups.pending.length }}</view></view>
    <view class="filter"><button v-for="tab in tabs" :key="tab.key" :class="{active:activeTab===tab.key}" @click="activeTab=tab.key">{{tab.label}}<text>{{groups[tab.key].length}}</text></button></view>
    <view v-if="loading" class="refresh-note">正在更新待办…</view>
    <view v-if="error" class="read-error"><text>{{ error }}</text><button :disabled="loading" @click="refreshTasks(true)">重新读取</button></view>
    <view v-for="task in visibleTasks" :key="task.id" :class="['task',task.kind]" @click="openTask(task)"><view class="task-icon">{{task.icon}}</view><view class="task-copy"><text class="task-label">{{task.tripTitle}}</text><text class="task-title">{{task.title}}</text><text class="task-description">{{task.description}}</text><button>{{task.action}}</button></view></view>
    <view v-if="!loading&&!error&&!visibleTasks.length" class="empty"><text>{{emptyText}}</text><text>切换其他分类看看吧</text></view>
  </view></view>
</template>
<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { onHide, onShow, onUnload } from '@dcloudio/uni-app'
import AppHeader from '../../components/AppHeader.vue'
import { ensureLogin } from '../../services/modules/auth'
import { tripApi } from '../../services/modules/trips'
import { memberApi } from '../../services/modules/members'
import { feedbackApi } from '../../services/modules/feedback'
import { ApiError } from '../../services/api-error'
import { buildPlanningTasks, canCollectPreferences, isTripActive } from '../../services/planning-status'
import type { PlanningTask as Task, TaskKind as Kind } from '../../services/planning-status'
import type { FeedbackRecord } from '../../types/feedback'
const activeTab=ref<Kind>('pending'),tasks=ref<Task[]>([]),loading=ref(false)
const error = ref('')
let refreshTimer:ReturnType<typeof setInterval>|null=null
let visible = false
let lifecycle = 0
let inFlight = false
let refreshQueued = false
let allowedTripIds: Set<string> | null = null
let taskOwnerId = ''
const tabs:Array<{key:Kind;label:string}>=[{key:'pending',label:'待处理'},{key:'waiting',label:'等待中'},{key:'completed',label:'已完成'}]
const groups=computed<Record<Kind,Task[]>>(()=>({pending:tasks.value.filter(t=>t.kind==='pending'),waiting:tasks.value.filter(t=>t.kind==='waiting'),completed:tasks.value.filter(t=>t.kind==='completed')}))
const visibleTasks=computed(()=>groups.value[activeTab.value])
const emptyText=computed(()=>activeTab.value==='pending'?'当前没有需要你处理的事项':activeTab.value==='waiting'?'当前没有等待中的事项':'还没有已完成的事项')
function openTask(task:Task){uni.setStorageSync('currentTripId',task.tripId);uni.navigateTo({url:task.route})}
async function refreshTasks(showLoading=false){
  if (!visible) return
  if (inFlight) {
    if (showLoading) refreshQueued = true
    return
  }
  const revision = lifecycle
  const isCurrent = () => visible && lifecycle === revision
  inFlight = true
  if(showLoading)loading.value=true
  try{
    const user=await ensureLogin()
    if (!isCurrent()) return
    if (taskOwnerId !== user.id) {
      tasks.value = []
      allowedTripIds = null
      taskOwnerId = user.id
    }
    const trips=await tripApi.list()
    if (!isCurrent()) return
    const now = Date.now()
    const reviewTrips = trips.filter((trip) => ['reviewing', 'manual_resolution'].includes(trip.status)
      && isTripActive(trip, now) && trip.members.some((member) => member.id === user.id))
    const ownerTrips=trips.filter((trip)=>trip.organizer_id===user.id&&canCollectPreferences(trip.status)&&isTripActive(trip,now))
    const [feedbackResults, approvalResults] = await Promise.all([
      Promise.allSettled(reviewTrips.map((trip) => feedbackApi.getMine(trip.id, trip.current_version))),
      Promise.all(ownerTrips.map(async(trip)=>{
      try{
        const requests=await memberApi.joinRequests(trip.id)
        if(!requests.length)return null
        return{id:`${trip.id}-join-approval`,tripId:trip.id,tripTitle:trip.title,kind:'pending' as Kind,icon:'＋',title:`审批 ${requests.length} 个重新加入申请`,description:'被移出的成员正在等待你决定是否允许重新加入',action:'去审批',route:`/pages/room/room?tripId=${encodeURIComponent(trip.id)}`}
      }catch{return null}
      })),
    ])
    if (!isCurrent()) return
    const feedbackByTrip: Record<string, FeedbackRecord | null> = {}
    const inaccessibleTrips = new Set<string>()
    let feedbackFailures = 0
    for (const [index, result] of feedbackResults.entries()) {
      const reviewedTrip = reviewTrips[index]
      if (result.status === 'fulfilled') {
        const feedback = result.value
        if (feedback === null || (feedback.user_id === user.id && feedback.version === reviewedTrip.current_version)) {
          feedbackByTrip[reviewedTrip.id] = feedback
        } else feedbackFailures += 1
      } else {
        if (result.reason instanceof ApiError && result.reason.statusCode === 401) throw result.reason
        if (result.reason instanceof ApiError && result.reason.statusCode === 403) inaccessibleTrips.add(reviewedTrip.id)
        feedbackFailures += 1
      }
    }
    const planningTasks = buildPlanningTasks(trips.filter((trip) => !inaccessibleTrips.has(trip.id)), user.id, now, feedbackByTrip)
    const approvalTasks = approvalResults.filter((item):item is Task=>Boolean(item))
    tasks.value = [...planningTasks, ...approvalTasks].filter((task) => !allowedTripIds || allowedTripIds.has(task.tripId))
    error.value = feedbackFailures ? '部分旅行的反馈状态暂时无法确认，请从行程页核对或重新读取。' : ''
  }catch(readError){
    if (isCurrent()) {
      if (readError instanceof ApiError && [401, 403].includes(readError.statusCode || 0)) tasks.value = []
      error.value = readError instanceof Error ? readError.message : '待办加载失败，请稍后重试。'
    }
  }finally{
    inFlight = false
    if (isCurrent()) loading.value=false
    if (visible && refreshQueued) {
      refreshQueued = false
      void refreshTasks(true)
    }
  }
}
function stopRefreshing(){visible=false;lifecycle+=1;refreshQueued=false;if(refreshTimer)clearInterval(refreshTimer);refreshTimer=null;loading.value=false}
function handleMembershipUpdate(activeIds:string[]){allowedTripIds=new Set(activeIds);tasks.value=tasks.value.filter((task)=>allowedTripIds?.has(task.tripId))}
onMounted(()=>uni.$on('membership-trips-updated',handleMembershipUpdate))
onUnmounted(()=>uni.$off('membership-trips-updated',handleMembershipUpdate))
onShow(()=>{stopRefreshing();visible=true;void refreshTasks(true);refreshTimer=setInterval(()=>{void refreshTasks(false)},5000)})
onHide(stopRefreshing);onUnload(stopRefreshing)
</script>
<style scoped>
.page{min-height:100vh;background:linear-gradient(180deg,#eaf7e5,#f7faf5 520rpx);color:#1d2c22}.content{padding:8rpx 30rpx 60rpx}.header{display:flex;justify-content:space-between;align-items:center}.eyebrow{display:block;font-size:20rpx;letter-spacing:3rpx;color:#4c9863}.title{display:block;font-size:52rpx;font-weight:900;margin-top:5rpx}.subtitle{display:block;font-size:23rpx;color:#7e8a82;margin-top:7rpx}.count{width:70rpx;height:70rpx;border-radius:23rpx;background:#214b35;color:white;display:flex;align-items:center;justify-content:center;font-size:29rpx;font-weight:900}.filter{display:grid;grid-template-columns:repeat(3,1fr);gap:7rpx;margin:30rpx 0 22rpx;padding:7rpx;border-radius:25rpx;background:#dfeadd}.filter button{height:68rpx;margin:0;padding:0;border-radius:19rpx;background:transparent;color:#7d8b82;font-size:22rpx;display:flex;align-items:center;justify-content:center;gap:7rpx}.filter button text{font-size:18rpx}.filter button.active{background:white;color:#2b7449;font-weight:800;box-shadow:0 6rpx 18rpx rgba(39,78,50,.09)}.task{display:flex;gap:20rpx;margin-bottom:17rpx;padding:28rpx;border-radius:36rpx;background:white;border:1rpx solid #e1e9df;box-shadow:0 12rpx 34rpx rgba(42,78,51,.07)}.task.pending{background:linear-gradient(145deg,#eef9e9,#fff)}.task.completed{opacity:.82}.task-icon{width:72rpx;height:72rpx;flex:0 0 auto;border-radius:23rpx;background:#ddf1d9;color:#2e8050;display:flex;align-items:center;justify-content:center;font-size:29rpx;font-weight:850}.waiting .task-icon{background:#fff0dc;color:#a66d28}.completed .task-icon{background:#edf0ed;color:#78837b}.task-copy{flex:1}.task-label{display:block;font-size:21rpx;color:#4a9962}.task-title{display:block;font-size:28rpx;font-weight:850;margin-top:5rpx}.task-description{display:block;font-size:22rpx;color:#7e8982;line-height:1.5;margin-top:7rpx}.task button{width:auto;height:58rpx;margin:16rpx 0 0;padding:0 20rpx;border-radius:18rpx;background:#214b35;color:white;font-size:21rpx;display:flex;align-items:center;justify-content:center}.empty{padding:100rpx 20rpx;text-align:center;color:#8b968e}.empty text{display:block;font-size:23rpx}.empty text:first-child{font-size:29rpx;font-weight:800;color:#59665e}.empty text+text{margin-top:10rpx}

.refresh-note{padding:20rpx;text-align:center;color:#718074;font-size:22rpx}.read-error{display:flex;align-items:center;gap:18rpx;padding:22rpx;border-radius:24rpx;background:#fff0e8;margin-bottom:18rpx}.read-error text{flex:1;color:#9b6551;font-size:22rpx;line-height:1.5;word-break:break-word}.read-error button{margin:0;flex:0 0 auto;padding:0 16rpx;height:62rpx;border-radius:18rpx;background:#8c624e;color:white;font-size:21rpx;display:flex;align-items:center;justify-content:center}
</style>
