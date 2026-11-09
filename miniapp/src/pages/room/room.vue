<template>
  <view class="page">
    <view v-if="loading" class="state">正在读取旅行房间…</view>
    <view v-else-if="error" class="state error"><text>{{ error }}</text><button @click="loadTrip">重新连接</button></view>
    <template v-else-if="trip">
      <view class="intro"><text class="label">TRIP ROOM</text><text class="title">{{ trip.title }}</text><text class="meta">{{ trip.days }} 天 · {{ trip.cities.length }} 座城市 · {{ trip.start_date }}</text></view>

      <view class="card route-card">
        <view class="card-head"><text>城市路线</text><text class="badge">多城市</text></view>
        <view v-for="(stop,index) in trip.cities" :key="stop.city" class="stop">
          <view class="index">{{ index + 1 }}</view><view class="stop-copy"><text class="stop-city">{{ stop.city }}</text><text class="stop-meta">Day {{ stop.day_start }}–{{ stop.day_end }} · {{ stop.theme }}</text></view>
        </view>
      </view>

      <view class="card">
        <view class="card-head"><text>小队成员</text><text class="badge warn">{{ submittedCount }} / {{ trip.members.length }} 已提交</text></view>
        <view v-for="member in trip.members" :key="member.id" class="member-row"><view class="avatar">{{ member.avatar }}</view><text class="member-name">{{ member.nickname }}</text><text :class="['status',member.submitted?'done':'waiting']">{{ member.submitted ? '已完成' : '待填写' }}</text></view>
      </view>

      <view class="developer-note">当前是 Mock 房间。后端成员以后可以替换数据来源，页面代码不需要重写。</view>
      <button class="primary" :loading="generating" @click="generate">{{ generating ? 'AI 正在生成…' : '让 AI 生成候选行程' }}</button>
    </template>
  </view>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { api } from '../../services/api'
import type { Trip } from '../../types/contracts'

const trip = ref<Trip | null>(null)
const loading = ref(true)
const generating = ref(false)
const error = ref('')
const submittedCount = computed(() => trip.value?.members.filter((member) => member.submitted).length || 0)

async function loadTrip() {
  loading.value = true
  error.value = ''
  try { trip.value = await api.getTrip('demo-trip') }
  catch { error.value = '连接不到后端，请先运行 ./scripts/dev-backend.sh' }
  finally { loading.value = false }
}

async function generate() {
  generating.value = true
  try {
    await api.generatePlans('demo-trip')
    uni.navigateTo({ url: '/pages/plan/plan' })
  } catch {
    uni.showModal({ title: '生成失败', content: '请确认后端正在运行。', showCancel: false })
  } finally { generating.value = false }
}

onLoad(loadTrip)
</script>

<style scoped>
.page{min-height:100vh;padding:32rpx;background:linear-gradient(180deg,#eef8e9,#fbfdf9)}.state{padding:100rpx 30rpx;text-align:center;color:#6d786f}.state button{margin-top:30rpx;background:#20352a;color:white;border-radius:24rpx}.error{color:#b75f52}.intro{padding:18rpx 6rpx 32rpx}.label{display:block;font-size:19rpx;letter-spacing:3rpx;color:#6d786f}.title{display:block;font-size:46rpx;font-weight:800;margin-top:10rpx}.meta{display:block;color:#6d786f;font-size:23rpx;margin-top:10rpx}.card{background:white;border-radius:42rpx;padding:30rpx;margin-bottom:22rpx;box-shadow:0 14rpx 42rpx rgba(48,93,61,.09)}.route-card{background:linear-gradient(145deg,#dff2d6,#f8fcf5)}.card-head{display:flex;justify-content:space-between;align-items:center;font-size:29rpx;font-weight:800;margin-bottom:24rpx}.badge{padding:10rpx 16rpx;border-radius:99rpx;background:#dff3c9;color:#39764e;font-size:19rpx}.badge.warn{background:#fff1d9;color:#a26c22}.stop{display:flex;align-items:center;gap:20rpx;margin-top:20rpx}.index{width:62rpx;height:62rpx;border-radius:22rpx;background:#35a867;color:white;display:flex;align-items:center;justify-content:center;font-size:22rpx;font-weight:800}.stop-copy{flex:1}.stop-city{display:block;font-size:27rpx;font-weight:800}.stop-meta{display:block;font-size:20rpx;color:#6d786f;margin-top:5rpx}.member-row{display:flex;align-items:center;padding:16rpx 0;border-bottom:1rpx solid #edf2ea}.member-row:last-child{border-bottom:0}.avatar{width:62rpx;height:62rpx;border-radius:50%;background:#e5f0df;display:flex;align-items:center;justify-content:center}.member-name{font-size:25rpx;font-weight:700;margin-left:18rpx;flex:1}.status{font-size:20rpx}.done{color:#35a867}.waiting{color:#d2913a}.developer-note{font-size:20rpx;line-height:1.6;color:#6d786f;padding:0 10rpx 24rpx}.primary{background:#20352a;color:white;border-radius:30rpx;font-size:27rpx;font-weight:800;padding:8rpx}
</style>

