<template>
  <view class="page">
    <view class="brand">智游plan</view>
    <view class="card">
      <text class="title">登录后继续旅行</text>
      <text class="description">你的账号资料和旅行记录会保留。</text>
      <template v-if="mode === 'development'">
        <text class="label">选择已有测试账号</text>
        <scroll-view class="account-list" scroll-y>
          <button v-for="account in accounts" :key="account.deviceId" class="account" :class="{ selected: selected === account.deviceId && !newAccount }" :disabled="busy" @click="selectAccount(account.deviceId)">{{ account.label }}</button>
        </scroll-view>
        <button class="account" :class="{ selected: newAccount }" :disabled="busy" @click="newAccount = true">＋ 新建测试身份</button>
        <text class="description">这里可选择当前测试库中的已有账号，也可新建身份模拟不同成员。不会切换你的微信账号。</text>
      </template>
      <text v-else-if="mode === 'wechat'" class="description">将使用当前微信身份登录。如需换号，请先在微信中切换账号。</text>
      <text v-if="error" class="error">{{ error }}</text>
      <button v-if="!mode" class="account" :disabled="busy" @click="loadMode">重新读取登录方式</button>
      <button class="primary" :loading="busy" :disabled="busy || !mode" @click="signIn">{{ mode === 'development' ? '使用所选测试身份登录' : '微信登录' }}</button>
    </view>
  </view>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { getAuthMode, getSelectedTestAccount, getTestAccounts, isProfileComplete, loadTestAccounts, loginExplicitly } from '../../services/modules/auth'

const mode = ref<'development' | 'wechat' | null>(null)
const accounts = ref(getTestAccounts())
const selected = ref(getSelectedTestAccount())
const newAccount = ref(!selected.value)
const busy = ref(false)
const error = ref('')
function selectAccount(deviceId: string) { selected.value = deviceId; newAccount.value = false }
async function loadMode() {
  try {
    error.value = ''
    mode.value = await getAuthMode()
    accounts.value = mode.value === 'development' ? await loadTestAccounts() : []
    if (selected.value && !accounts.value.some((account) => account.deviceId === selected.value)) newAccount.value = true
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '暂时无法读取登录方式'
  }
}
async function signIn() {
  if (busy.value || !mode.value) return
  busy.value = true
  error.value = ''
  try {
    const user = await loginExplicitly(mode.value === 'development' && !newAccount.value ? selected.value : undefined, mode.value === 'development' && newAccount.value)
    uni.reLaunch({ url: isProfileComplete(user) ? '/pages/index/index' : '/pages/onboarding/onboarding' })
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '登录失败，请重试'
  } finally {
    busy.value = false
  }
}
onLoad(loadMode)
</script>

<style scoped>
.page{min-height:100vh;box-sizing:border-box;padding:calc(80rpx + env(safe-area-inset-top)) 32rpx 60rpx;background:linear-gradient(160deg,#e7f5df,#f7faf5);color:#1d2c22}.brand{font-size:32rpx;font-weight:900;color:#285b3b}.card{margin-top:70rpx;padding:38rpx 30rpx;border-radius:38rpx;background:white;border:1rpx solid #dfe9dd}.title{display:block;font-size:38rpx;font-weight:900}.description{display:block;margin-top:18rpx;color:#758279;font-size:23rpx;line-height:1.6}.label{display:block;margin-top:30rpx;font-size:25rpx;font-weight:800}.account{margin-top:18rpx;padding:18rpx 22rpx;border:2rpx solid #e1e9de;border-radius:22rpx;background:#f7faf5;text-align:left;color:#405e49;font-size:25rpx;line-height:1.5}.account.selected{background:#e2f3dc;border-color:#65a87a;color:#215d3a}.primary{margin-top:30rpx;padding:24rpx;border-radius:25rpx;background:#245c3c;color:white;font-size:26rpx;line-height:1.5}.primary[disabled]{opacity:.5}.error{display:block;margin-top:20rpx;color:#b15445;font-size:23rpx;line-height:1.5}
.account-list{height:360rpx;max-height:40vh;margin-top:8rpx}
</style>
