<template>
  <view class="page">
    <view class="intro"><text class="title">回收站</text><text class="subtitle">删除的旅行记录保留14天，恢复后会重新计入旅行列表和个人统计。</text></view>
    <view v-if="loading" class="empty">正在读取…</view>
    <view v-else-if="!items.length" class="empty"><text>回收站是空的</text><text>已删除的旅行会暂时保存在这里</text></view>
    <view v-for="item in items" :key="item.trip.id" class="card">
      <view><text class="trip-title">{{ item.trip.title }}</text><text class="meta">{{ item.trip.start_date }} 至 {{ item.trip.end_date }}</text><text class="expiry">还可恢复 {{ daysLeft(item.expires_at) }} 天</text></view>
      <button @click="restore(item.trip.id)">恢复</button>
    </view>
  </view>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { tripApi } from '../../services/modules/trips'
import type { Trip } from '../../types/trip'

type RecycleItem = { trip: Trip; archived_at: string; expires_at: string }
const items = ref<RecycleItem[]>([])
const loading = ref(false)
function daysLeft(expiresAt: string) { return Math.max(1, Math.ceil((new Date(expiresAt).getTime() - Date.now()) / 86400000)) }
async function load() { loading.value = true; try { items.value = await tripApi.recycleBin() } catch (error) { uni.showToast({ title: error instanceof Error ? error.message : '加载失败', icon: 'none' }) } finally { loading.value = false } }
async function restore(id: string) { try { await tripApi.restore(id); items.value = items.value.filter((item) => item.trip.id !== id); uni.showToast({ title: '旅行已恢复', icon: 'success' }) } catch (error) { uni.showToast({ title: error instanceof Error ? error.message : '恢复失败', icon: 'none' }) } }
onShow(load)
</script>

<style scoped>
.page{min-height:100vh;padding:34rpx;background:linear-gradient(180deg,#eaf7e5,#f8fbf6);color:#1d2c22}.intro{padding:20rpx 4rpx 30rpx}.title{display:block;font-size:48rpx;font-weight:900}.subtitle{display:block;margin-top:10rpx;font-size:23rpx;line-height:1.55;color:#78847c}.card{display:flex;align-items:center;justify-content:space-between;gap:20rpx;margin-bottom:18rpx;padding:30rpx;border-radius:34rpx;background:white;border:1rpx solid #e1e9df;box-shadow:0 12rpx 34rpx rgba(42,78,51,.07)}.trip-title{display:block;font-size:29rpx;font-weight:850}.meta,.expiry{display:block;margin-top:8rpx;font-size:21rpx;color:#7e8982}.expiry{color:#a06f35}.card button{width:120rpx;height:66rpx;flex:0 0 auto;margin:0;padding:0;border-radius:21rpx;background:#dff1d9;color:#28784a;font-size:22rpx;font-weight:800;display:flex;align-items:center;justify-content:center}.empty{padding:120rpx 20rpx;text-align:center;color:#88938b}.empty text{display:block;font-size:24rpx}.empty text:first-child{font-size:30rpx;font-weight:800;color:#526057}.empty text+text{margin-top:10rpx}
</style>
