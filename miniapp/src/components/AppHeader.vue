<template>
  <view class="app-header" :style="{ height: `${headerHeight}px` }">
    <view class="status-space" :style="{ height: `${statusBarHeight}px` }" />
    <view class="bar" :style="{ height: `${navigationHeight}px` }">
      <text v-if="title">{{ title }}</text>
    </view>
  </view>
</template>

<script setup lang="ts">
import { ref } from 'vue'

withDefaults(defineProps<{ title?: string }>(), { title: '智游plan' })

const statusBarHeight = ref(24)
const navigationHeight = ref(52)
const headerHeight = ref(76)

try {
  const system = uni.getSystemInfoSync()
  const statusHeight = Number(system.statusBarHeight) || 24
  let barHeight = 52

  // #ifdef MP-WEIXIN
  const menu = uni.getMenuButtonBoundingClientRect()
  const verticalGap = Math.max(6, menu.top - statusHeight)
  barHeight = Math.max(48, menu.height + verticalGap * 2)
  // #endif

  statusBarHeight.value = statusHeight
  navigationHeight.value = barHeight
  headerHeight.value = statusHeight + barHeight
} catch {
  // 非微信预览环境使用上面的安全默认值。
}
</script>

<style scoped>
.app-header{width:100%;background:transparent;box-sizing:border-box}
.bar{position:relative;display:flex;align-items:center;justify-content:center;box-sizing:border-box}
.bar>text{font-size:32rpx;font-weight:750;line-height:1;color:#172b20;white-space:nowrap}
</style>
