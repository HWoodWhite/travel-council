<template>
  <view class="page"><AppHeader title="" /><view class="content">
    <view class="header"><view><text class="eyebrow">TO-DO</text><text class="title">我的待办</text><text class="subtitle">只展示仍有效的旅行任务</text></view><view class="count">{{ groups.pending.length }}</view></view>
    <view class="filter"><button v-for="tab in tabs" :key="tab.key" :class="{active:activeTab===tab.key}" @click="activeTab=tab.key">{{tab.label}}<text>{{groups[tab.key].length}}</text></button></view>
    <view v-for="task in visibleTasks" :key="task.id" :class="['task',task.kind]" @click="openTask(task)"><view class="task-icon">{{task.icon}}</view><view class="task-copy"><text class="task-label">{{task.tripTitle}}</text><text class="task-title">{{task.title}}</text><text class="task-description">{{task.description}}</text><button>{{task.action}}</button></view></view>
    <view v-if="!loading&&!visibleTasks.length" class="empty"><text>{{emptyText}}</text><text>切换其他分类看看吧</text></view>
  </view></view>
</template>
<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { onHide, onShow, onUnload } from '@dcloudio/uni-app'
import AppHeader from '../../components/AppHeader.vue'
import { ensureLogin } from '../../services/modules/auth'
import { tripApi } from '../../services/modules/trips'
import { memberApi } from '../../services/modules/members'
import type { Trip } from '../../types/trip'
type Kind='pending'|'waiting'|'completed'
type Task={id:string;tripId:string;tripTitle:string;kind:Kind;icon:string;title:string;description:string;action:string;route:string}
const activeTab=ref<Kind>('pending'),tasks=ref<Task[]>([]),loading=ref(false)
let refreshTimer:ReturnType<typeof setInterval>|null=null
const tabs:Array<{key:Kind;label:string}>=[{key:'pending',label:'待处理'},{key:'waiting',label:'等待中'},{key:'completed',label:'已完成'}]
const groups=computed<Record<Kind,Task[]>>(()=>({pending:tasks.value.filter(t=>t.kind==='pending'),waiting:tasks.value.filter(t=>t.kind==='waiting'),completed:tasks.value.filter(t=>t.kind==='completed')}))
const visibleTasks=computed(()=>groups.value[activeTab.value])
const emptyText=computed(()=>activeTab.value==='pending'?'当前没有需要你处理的事项':activeTab.value==='waiting'?'当前没有等待中的事项':'还没有已完成的事项')
function buildTasks(trips:Trip[],userId:string){const result:Task[]=[];const now=Date.now();for(const trip of trips){const endAt=new Date(`${trip.end_date||trip.start_date}T${trip.end_time||'23:59'}:00`).getTime();if(trip.status==='dissolved'||endAt<now)continue;const me=trip.members.find(m=>m.id===userId);if(!me)continue;const left=trip.members.filter(m=>!m.submitted).length;const add=(suffix:string,kind:Kind,icon:string,title:string,description:string,action:string,route:string)=>result.push({id:`${trip.id}-${suffix}`,tripId:trip.id,tripTitle:trip.title,kind,icon,title,description,action,route});if(!me.submitted)add('need','pending','✎','填写我的旅行需求','补充预算、节奏、兴趣、饮食和步行限制','去填写',`/pages/preference/preference?tripId=${trip.id}`);else add('need-done','completed','✓','旅行需求已提交','你的需求已经进入本次规划','查看需求',`/pages/preference/preference?tripId=${trip.id}`);if(me.submitted&&left>0)add('members','waiting','⋯',`等待 ${left} 名队友填写需求`,'队友完成后，发起人即可启动规划','查看进度',`/pages/room/room?tripId=${trip.id}`);if(left===0&&trip.status==='collecting'){const owner=trip.organizer_id===userId;add('generate',owner?'pending':'waiting',owner?'✦':'⋯',owner?'成员需求已收齐，生成行程':'等待发起人生成行程',owner?'现在可以让AI整合全员需求':'需求已经收齐，发起人正在处理',owner?'去生成':'查看小队',`/pages/room/room?tripId=${trip.id}`)}if(['planning','awaiting_decision','revising'].includes(trip.status))add('planning','waiting','AI','行程正在生成或调整','完成后会进入全员反馈阶段','查看进度',`/pages/room/room?tripId=${trip.id}`);if(trip.status==='reviewing')add('review','pending','☑','查看并提交本版反馈','选择可以接受，或说明需要修改的地方','查看行程',`/pages/plan/plan?tripId=${trip.id}`);if(trip.status==='confirmed')add('confirmed','completed','✓','最终行程已确认','计划已经锁定，可以随时查看','查看行程',`/pages/plan/plan?tripId=${trip.id}`)}tasks.value=result}
function openTask(task:Task){uni.setStorageSync('currentTripId',task.tripId);uni.navigateTo({url:task.route})}
async function refreshTasks(showLoading=false){
  if(showLoading)loading.value=true
  try{
    const user=await ensureLogin()
    const trips=await tripApi.list()
    buildTasks(trips,user.id)
    const ownerTrips=trips.filter((trip)=>trip.organizer_id===user.id&&trip.status!=='dissolved')
    const approvalTasks=(await Promise.all(ownerTrips.map(async(trip)=>{
      try{
        const requests=await memberApi.joinRequests(trip.id)
        if(!requests.length)return null
        return{id:`${trip.id}-join-approval`,tripId:trip.id,tripTitle:trip.title,kind:'pending' as Kind,icon:'＋',title:`审批 ${requests.length} 个重新加入申请`,description:'被移出的成员正在等待你决定是否允许重新加入',action:'去审批',route:`/pages/room/room?tripId=${trip.id}`}
      }catch{return null}
    }))).filter((item):item is Task=>Boolean(item))
    tasks.value.push(...approvalTasks)
  }catch(error){
    if(showLoading){tasks.value=[];uni.showToast({title:error instanceof Error?error.message:'待办加载失败',icon:'none'})}
  }finally{if(showLoading)loading.value=false}
}
function stopRefreshing(){if(refreshTimer)clearInterval(refreshTimer);refreshTimer=null}
function handleMembershipUpdate(activeIds:string[]){const allowed=new Set(activeIds);tasks.value=tasks.value.filter((task)=>allowed.has(task.tripId))}
onMounted(()=>uni.$on('membership-trips-updated',handleMembershipUpdate))
onUnmounted(()=>uni.$off('membership-trips-updated',handleMembershipUpdate))
onShow(async()=>{await refreshTasks(true);stopRefreshing();refreshTimer=setInterval(()=>refreshTasks(false),5000)})
onHide(stopRefreshing);onUnload(stopRefreshing)
</script>
<style scoped>
.page{min-height:100vh;background:linear-gradient(180deg,#eaf7e5,#f7faf5 520rpx);color:#1d2c22}.content{padding:8rpx 30rpx 60rpx}.header{display:flex;justify-content:space-between;align-items:center}.eyebrow{display:block;font-size:20rpx;letter-spacing:3rpx;color:#4c9863}.title{display:block;font-size:52rpx;font-weight:900;margin-top:5rpx}.subtitle{display:block;font-size:23rpx;color:#7e8a82;margin-top:7rpx}.count{width:70rpx;height:70rpx;border-radius:23rpx;background:#214b35;color:white;display:flex;align-items:center;justify-content:center;font-size:29rpx;font-weight:900}.filter{display:grid;grid-template-columns:repeat(3,1fr);gap:7rpx;margin:30rpx 0 22rpx;padding:7rpx;border-radius:25rpx;background:#dfeadd}.filter button{height:68rpx;margin:0;padding:0;border-radius:19rpx;background:transparent;color:#7d8b82;font-size:22rpx;display:flex;align-items:center;justify-content:center;gap:7rpx}.filter button text{font-size:18rpx}.filter button.active{background:white;color:#2b7449;font-weight:800;box-shadow:0 6rpx 18rpx rgba(39,78,50,.09)}.task{display:flex;gap:20rpx;margin-bottom:17rpx;padding:28rpx;border-radius:36rpx;background:white;border:1rpx solid #e1e9df;box-shadow:0 12rpx 34rpx rgba(42,78,51,.07)}.task.pending{background:linear-gradient(145deg,#eef9e9,#fff)}.task.completed{opacity:.82}.task-icon{width:72rpx;height:72rpx;flex:0 0 auto;border-radius:23rpx;background:#ddf1d9;color:#2e8050;display:flex;align-items:center;justify-content:center;font-size:29rpx;font-weight:850}.waiting .task-icon{background:#fff0dc;color:#a66d28}.completed .task-icon{background:#edf0ed;color:#78837b}.task-copy{flex:1}.task-label{display:block;font-size:21rpx;color:#4a9962}.task-title{display:block;font-size:28rpx;font-weight:850;margin-top:5rpx}.task-description{display:block;font-size:22rpx;color:#7e8982;line-height:1.5;margin-top:7rpx}.task button{width:auto;height:58rpx;margin:16rpx 0 0;padding:0 20rpx;border-radius:18rpx;background:#214b35;color:white;font-size:21rpx;display:flex;align-items:center;justify-content:center}.empty{padding:100rpx 20rpx;text-align:center;color:#8b968e}.empty text{display:block;font-size:23rpx}.empty text:first-child{font-size:29rpx;font-weight:800;color:#59665e}.empty text+text{margin-top:10rpx}
</style>
