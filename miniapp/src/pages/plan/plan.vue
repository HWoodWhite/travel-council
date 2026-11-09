<template>
  <view class="page">
    <view v-if="loading" class="state">正在读取候选行程…</view>
    <view v-else-if="error" class="state error">{{ error }}</view>
    <template v-else-if="activePlan">
      <view class="summary">
        <view class="recommend">AI 推荐</view>
        <text class="plan-name">{{ activePlan.name }}</text>
        <text class="plan-summary">{{ activePlan.summary }}</text>
        <view class="metrics"><view><text>{{ activePlan.score }}</text><text>综合评分</text></view><view><text>¥{{ activePlan.estimated_cost_per_member }}</text><text>人均估算</text></view><view><text>{{ paceText }}</text><text>旅行节奏</text></view></view>
      </view>

      <scroll-view class="plan-tabs" scroll-x>
        <button v-for="(plan,index) in plans" :key="plan.id" :class="['plan-tab',index===activePlanIndex?'active':'']" @click="selectPlan(index)">方案 {{ String.fromCharCode(65+index) }} · {{ plan.name }}</button>
      </scroll-view>
      <scroll-view class="day-tabs" scroll-x>
        <button v-for="day in activePlan.days" :key="day.day" :class="['day-tab',day.day===activeDay?'active':'']" @click="activeDay=day.day">Day {{ day.day }}</button>
      </scroll-view>

      <view v-if="currentDay" class="city-card"><view><text>DAY {{ currentDay.day }} · {{ currentDay.city }}</text><text>{{ currentDay.theme }}</text></view><text class="city-emoji">{{ currentDay.city === '顺德' ? '🥢' : currentDay.city === '佛山' ? '🦁' : '🏮' }}</text></view>
      <view v-if="currentDay" class="timeline">
        <view v-for="node in currentDay.nodes" :key="node.id" class="node">
          <view :class="['dot',node.type==='intercity_transport'?'transport':'']">{{ node.type === 'intercity_transport' ? '↗' : '•' }}</view>
          <view class="node-card"><text class="time">{{ node.start_time }}–{{ node.end_time }}</text><text class="node-title">{{ node.title }}</text><text class="node-copy">{{ node.description }} · 约 ¥{{ node.estimated_cost }}</text><text v-if="node.inspirations.length" class="inspiration">♥ 小红书相关灵感</text></view>
        </view>
      </view>
      <view v-if="activePlan.warnings.length" class="warning"><text>待协商</text><text>{{ activePlan.warnings[0] }}</text></view>
    </template>
  </view>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { api } from '../../services/api'
import type { Plan } from '../../types/contracts'

const plans = ref<Plan[]>([])
const activePlanIndex = ref(0)
const activeDay = ref(1)
const loading = ref(true)
const error = ref('')
const activePlan = computed(() => plans.value[activePlanIndex.value])
const currentDay = computed(() => activePlan.value?.days.find((day) => day.day === activeDay.value))
const paceText = computed(() => ({ relaxed: '轻松', balanced: '适中', packed: '紧凑' }[activePlan.value?.pace || 'balanced']))

function selectPlan(index: number) { activePlanIndex.value = index; activeDay.value = plans.value[index]?.days[0]?.day || 1 }

onLoad(async () => {
  try { plans.value = (await api.getPlans('demo-trip')).plans }
  catch { error.value = '无法读取方案，请确认后端正在运行。' }
  finally { loading.value = false }
})
</script>

<style scoped>
.page{min-height:100vh;padding:28rpx 32rpx 70rpx;background:linear-gradient(180deg,#eef8e9,#fbfdf9)}.state{padding:100rpx 30rpx;text-align:center;color:#6d786f}.error{color:#b75f52}.summary{background:linear-gradient(135deg,#d7efcd,#eff8e9);border-radius:46rpx;padding:34rpx}.recommend{display:inline-flex;padding:9rpx 15rpx;border-radius:99rpx;background:#35a867;color:white;font-size:19rpx}.plan-name{display:block;font-size:40rpx;font-weight:800;margin-top:18rpx}.plan-summary{display:block;font-size:21rpx;color:#6d786f;line-height:1.5;margin-top:8rpx}.metrics{display:grid;grid-template-columns:repeat(3,1fr);gap:12rpx;margin-top:26rpx}.metrics view{background:rgba(255,255,255,.72);border-radius:24rpx;padding:20rpx}.metrics text:first-child{display:block;font-size:28rpx;font-weight:800}.metrics text:last-child{display:block;font-size:17rpx;color:#6d786f;margin-top:5rpx}.plan-tabs,.day-tabs{white-space:nowrap;margin-top:20rpx}.plan-tab,.day-tab{display:inline-flex;width:auto;margin:0 10rpx 0 0;border-radius:22rpx;background:#e6eee3;color:#6d786f;font-size:21rpx;padding:4rpx 22rpx}.plan-tab.active{background:#20352a;color:white}.day-tab.active{background:#35a867;color:white}.city-card{display:flex;justify-content:space-between;align-items:center;background:#20352a;color:white;border-radius:34rpx;padding:26rpx 30rpx;margin-top:20rpx}.city-card text:first-child{display:block;font-size:19rpx;opacity:.7}.city-card view text:last-child{display:block;font-size:29rpx;font-weight:800;margin-top:7rpx}.city-emoji{font-size:44rpx}.timeline{position:relative;padding-top:22rpx}.node{display:grid;grid-template-columns:52rpx 1fr;gap:18rpx;margin-bottom:18rpx}.dot{width:50rpx;height:50rpx;border-radius:18rpx;background:#35a867;color:white;display:flex;align-items:center;justify-content:center;z-index:2}.dot.transport{background:#f5a94f}.node-card{background:white;border-radius:34rpx;padding:24rpx;box-shadow:0 12rpx 38rpx rgba(48,93,61,.09)}.time{display:block;font-size:19rpx;color:#35a867;font-weight:800}.node-title{display:block;font-size:27rpx;font-weight:800;margin-top:7rpx}.node-copy{display:block;font-size:20rpx;color:#6d786f;margin-top:7rpx}.inspiration{display:inline-flex;font-size:18rpx;color:#d25e61;background:#fff0f0;padding:9rpx 12rpx;border-radius:14rpx;margin-top:14rpx}.warning{background:#fff7e7;border-left:8rpx solid #f5a94f;border-radius:28rpx;padding:24rpx;margin-top:26rpx}.warning text:first-child{display:block;color:#a26c22;font-weight:800;font-size:21rpx}.warning text:last-child{display:block;font-size:21rpx;line-height:1.55;color:#6d786f;margin-top:8rpx}
</style>
