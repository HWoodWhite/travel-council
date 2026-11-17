<template>
  <view class="page">
    <view class="hero">
      <text class="kicker">WELCOME ABOARD</text>
      <text class="title">先认识一下你</text>
      <text class="subtitle">这个身份会显示在旅行小队中，之后可以在“我的”页面随时修改。</text>
    </view>

    <view class="card">
      <button class="avatar" open-type="chooseAvatar" @chooseavatar="chooseAvatar">
        <image v-if="avatarPreview" :src="avatarPreview" mode="aspectFill" />
        <text v-else>{{ initial }}</text>
        <view class="camera">＋</view>
      </button>
      <text class="avatar-tip">{{ developmentMode ? '选择头像，或使用默认昵称头像' : '选择头像' }}</text>

      <view class="field">
        <text>旅行昵称</text>
        <input v-model="nickname" type="nickname" maxlength="20" placeholder="请输入大家容易认出的昵称" />
        <text class="counter">{{ nickname.length }}/20</text>
      </view>

      <view class="field gender-field">
        <text>性别</text>
        <text class="field-help">仅在确实影响安排时供规划参考，不会据此推断你的偏好。</text>
        <view class="gender-options">
          <button v-for="option in genderOptions" :key="option.value" :class="{ active: gender === option.value }" @click="gender = option.value">{{ option.label }}</button>
        </view>
      </view>

      <view class="privacy"><text>✓</text><text>微信静默登录只用于识别账号；头像、昵称和性别由你主动填写，不会读取其他微信资料。</text></view>
      <button class="primary" :loading="saving" :disabled="saving" @click="completeProfile">完成，开始规划旅行</button>
    </view>
    <button class="switch-account" :disabled="saving" @click="switchAccount">换个账号登录</button>
  </view>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { ensureLogin, getAuthMode, logout, POST_ONBOARDING_ROUTE_KEY } from '../../services/modules/auth'
import { userApi } from '../../services/modules/users'
import { resolveAssetUrl } from '../../services/request'

const nickname = ref('')
const avatarPreview = ref('')
const avatarDataUrl = ref('')
const saving = ref(false)
const developmentMode = ref(false)
const gender = ref<'female' | 'male' | ''>('')
const genderOptions = [
  { label: '女', value: 'female' as const },
  { label: '男', value: 'male' as const },
]
const initial = computed(() => nickname.value.trim().slice(0, 1) || '旅')

function switchAccount() {
  if (saving.value) return
  // Local sign-out is synchronous; a temporary network failure must not trap
  // an unfinished new profile here or revoke any other account's session.
  void logout()
  uni.reLaunch({ url: '/pages/login/login' })
}

function fileToDataUrl(filePath: string): Promise<string> {
  const lower = filePath.toLowerCase()
  const mime = lower.endsWith('.png') ? 'image/png' : lower.endsWith('.webp') ? 'image/webp' : 'image/jpeg'
  return new Promise((resolve, reject) => {
    uni.getFileSystemManager().readFile({
      filePath,
      encoding: 'base64',
      success: (result) => resolve(`data:${mime};base64,${String(result.data)}`),
      fail: (error) => reject(new Error(error.errMsg || '头像读取失败')),
    })
  })
}

async function chooseAvatar(event: { detail: { avatarUrl?: string } }) {
  const path = event.detail.avatarUrl
  if (!path) return
  try {
    avatarPreview.value = path
    avatarDataUrl.value = await fileToDataUrl(path)
  } catch (error) {
    avatarPreview.value = ''
    uni.showToast({ title: error instanceof Error ? error.message : '头像读取失败', icon: 'none' })
  }
}

async function completeProfile() {
  const name = nickname.value.trim()
  if (!name) {
    uni.showToast({ title: '请先填写旅行昵称', icon: 'none' })
    return
  }
  if (!developmentMode.value && !avatarDataUrl.value && !avatarPreview.value) {
    uni.showToast({ title: '请选择一张头像', icon: 'none' })
    return
  }
  if (!gender.value) {
    uni.showToast({ title: '请选择性别', icon: 'none' })
    return
  }
  saving.value = true
  try {
    await userApi.update(name, gender.value)
    if (avatarDataUrl.value) await userApi.uploadAvatar(avatarDataUrl.value)
    const target = String(uni.getStorageSync(POST_ONBOARDING_ROUTE_KEY) || '/pages/index/index')
    uni.removeStorageSync(POST_ONBOARDING_ROUTE_KEY)
    uni.reLaunch({ url: target })
  } catch (error) {
    uni.showToast({ title: error instanceof Error ? error.message : '资料保存失败', icon: 'none' })
  } finally {
    saving.value = false
  }
}

onLoad(async () => {
  try {
    const user = await ensureLogin()
    if (user.nickname !== '微信用户') nickname.value = user.nickname
    avatarPreview.value = resolveAssetUrl(user.avatar_url)
    gender.value = user.gender || ''
    developmentMode.value = await getAuthMode() === 'development'
  } catch (error) {
    uni.showToast({ title: error instanceof Error ? error.message : '登录失败', icon: 'none' })
  }
})
</script>

<style scoped>
.switch-account{margin:28rpx auto 0;padding:18rpx;background:transparent;color:#3b7950;font-size:25rpx;line-height:1.5}
.page{min-height:100vh;padding:calc(34rpx + env(safe-area-inset-top)) 32rpx 60rpx;background:radial-gradient(circle at 85% 8%,#d5f1ce 0,transparent 34%),linear-gradient(180deg,#eef9e9,#f8fbf6);color:#1b2b21}.brand{display:flex;align-items:center;gap:12rpx;font-size:25rpx;font-weight:900;color:#214b35}.brand text:first-child{width:45rpx;height:45rpx;border-radius:16rpx;background:#3fa866;color:white;display:flex;align-items:center;justify-content:center}.hero{padding:70rpx 12rpx 35rpx}.kicker{display:block;font-size:17rpx;letter-spacing:4rpx;color:#3b9560}.title{display:block;margin-top:14rpx;font-size:56rpx;font-weight:900}.subtitle{display:block;margin-top:16rpx;max-width:600rpx;font-size:22rpx;line-height:1.65;color:#748078}.card{padding:42rpx 34rpx;border-radius:48rpx;background:white;border:1rpx solid #e0eadf;box-shadow:0 24rpx 70rpx rgba(42,84,51,.11)}.avatar{position:relative;width:140rpx;height:140rpx;margin:0 auto;padding:0;border-radius:47rpx;background:#e4f3dd;color:#28563a;display:flex;align-items:center;justify-content:center;overflow:visible;font-size:52rpx;font-weight:900;border:7rpx solid #f0f7ed}.avatar image{width:100%;height:100%;border-radius:39rpx}.camera{position:absolute;right:-13rpx;bottom:-13rpx;width:43rpx;height:43rpx;border:5rpx solid white;border-radius:50%;background:#3fa866;color:white;display:flex;align-items:center;justify-content:center;font-size:26rpx}.avatar-tip{display:block;text-align:center;margin-top:17rpx;font-size:19rpx;color:#7e8a82}.field{position:relative;margin-top:38rpx}.field>text:first-child{display:block;font-size:23rpx;font-weight:850;margin:0 4rpx 12rpx}.field input{height:92rpx;padding:0 75rpx 0 23rpx;border-radius:25rpx;background:#f5f9f3;border:2rpx solid #dfe9dd;font-size:24rpx}.counter{position:absolute;right:21rpx;bottom:31rpx;font-size:17rpx;color:#98a29b}.privacy{display:flex;gap:12rpx;margin-top:24rpx;padding:20rpx;border-radius:22rpx;background:#edf7ea;color:#6c7c71;font-size:18rpx;line-height:1.55}.privacy text:first-child{color:#339359;font-weight:900}.primary{height:96rpx;margin-top:28rpx;padding:0;border-radius:29rpx;background:linear-gradient(135deg,#214b35,#3f9560);color:white;font-size:26rpx;font-weight:850;box-shadow:0 18rpx 36rpx rgba(33,75,53,.2);display:flex;align-items:center;justify-content:center;line-height:1.2}.primary::after{border:0}
.field-help{display:block;margin:-3rpx 4rpx 15rpx;font-size:20rpx;line-height:1.5;color:#7e8a82}.gender-options{display:grid;grid-template-columns:repeat(2,1fr);gap:12rpx}.gender-options button{height:76rpx;margin:0;padding:0;border-radius:22rpx;background:#f2f7ef;color:#65736a;font-size:23rpx;display:flex;align-items:center;justify-content:center;line-height:1.2}.gender-options button.active{background:#dff1d8;color:#246b43;border:2rpx solid #67ae7d;font-weight:800}
</style>
