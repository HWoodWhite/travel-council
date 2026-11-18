<template>
  <view class="page">
    <view class="hero">
      <view class="hero-icon"><text>⌖</text><text>＋</text></view>
      <text class="kicker">JOIN THE JOURNEY</text>
      <text class="title">加入朋友的旅行</text>
      <text class="subtitle">输入邀请码和昵称，就可以进入旅行房间并填写自己的需求。</text>
      <view class="stars"><text>✦</text><text>·</text><text>✦</text></view>
    </view>

    <view class="join-card">
      <view class="field-head"><view class="field-icon green">⌁</view><view><text>旅行邀请码</text><text>由旅行小队成员分享的六位字母或数字</text></view></view>
      <view class="code-inputs" @click="focusCode">
        <input ref="codeInput" v-model="inviteCode" maxlength="6" :focus="codeFocused" @blur="codeFocused=false" />
        <view v-for="index in 6" :key="index" :class="['code-box', inviteCode.length === index - 1 && codeFocused && 'active']">{{ inviteCode[index - 1] || '' }}</view>
      </view>

      <view class="divider" />

      <view class="field-head"><view class="field-icon lilac">☺</view><view><text>以当前身份加入</text><text>头像和昵称可在“我的”页面修改</text></view></view>
      <view class="identity"><view>{{ currentUser?.nickname?.slice(0, 1) || '旅' }}</view><text>{{ currentUser?.nickname || '正在读取身份…' }}</text></view>

      <button class="join-button" :loading="joining" :disabled="joining" @click="join">{{ joining ? '正在加入…' : '确认加入旅行' }}</button>
    </view>

    <view class="safe-note"><text>🔒</text><text>加入后，你的个人需求由自己填写。发起人可以看到提交状态，但不会替你修改需求。</text></view>
  </view>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { ensureLogin, getCachedUser, isProfileComplete, POST_ONBOARDING_ROUTE_KEY } from '../../services/modules/auth'
import { tripApi } from '../../services/modules/trips'
import type { User } from '../../types/user'

const inviteCode = ref('')
const currentUser = ref<User | null>(null)
const joining = ref(false)
const codeFocused = ref(false)

watch(inviteCode, (value) => {
  const normalized = value.replace(/[^a-zA-Z0-9]/g, '').toUpperCase().slice(0, 6)
  if (normalized !== value) inviteCode.value = normalized
})

function focusCode() {
  codeFocused.value = true
}

async function join() {
  if (inviteCode.value.length !== 6) {
    uni.showToast({ title: '请输入六位邀请码', icon: 'none' })
    return
  }
  joining.value = true
  try {
    const user = currentUser.value || await ensureLogin()
    if (!isProfileComplete(user)) {
      uni.setStorageSync(POST_ONBOARDING_ROUTE_KEY, `/pages/join/join?inviteCode=${inviteCode.value}`)
      uni.reLaunch({ url: '/pages/onboarding/onboarding' })
      return
    }
    const result = await tripApi.join({
      invite_code: inviteCode.value,
      nickname: user.nickname,
    })
    if (result.status === 'pending' || !result.trip) {
      uni.showModal({ title: '申请待审批', content: '重新加入需要发起人同意。若行程先发布，这次申请将过期。', showCancel: false, success: () => uni.switchTab({ url: '/pages/travel/travel' }) })
      return
    }
    const trip = result.trip
    uni.setStorageSync('currentTripId', trip.id)
    uni.showToast({ title: '加入成功', icon: 'success' })
    setTimeout(() => uni.redirectTo({ url: `/pages/room/room?tripId=${trip.id}` }), 450)
  } catch (caught) {
    uni.showModal({
      title: '暂时无法加入',
      content: caught instanceof Error ? caught.message : '请核对邀请码，或联系旅行发起人。',
      showCancel: false,
    })
  } finally {
    joining.value = false
  }
}

onLoad(async (options) => {
  inviteCode.value = String(options?.inviteCode || '').toUpperCase().slice(0, 6)
  if (!inviteCode.value) codeFocused.value = true
  try {
    currentUser.value = getCachedUser() || await ensureLogin()
  } catch {
    // 加入时会再次尝试登录。
  }
})
</script>

<style scoped>
.page{min-height:100vh;padding:28rpx 32rpx calc(50rpx + env(safe-area-inset-bottom));background:linear-gradient(180deg,#e9f7e5,#f8fbf6 52%,#f3f7f1);color:#1d2b22}.hero{position:relative;overflow:hidden;border-radius:48rpx;padding:42rpx;background:linear-gradient(145deg,#214b35,#4a9662);color:white;box-shadow:0 28rpx 64rpx rgba(37,89,53,.2)}.hero-icon{width:98rpx;height:98rpx;border-radius:34rpx;background:rgba(255,255,255,.14);display:flex;align-items:center;justify-content:center;position:relative}.hero-icon text:first-child{font-size:51rpx;color:#dff5cf}.hero-icon text:last-child{position:absolute;right:-4rpx;bottom:-5rpx;width:35rpx;height:35rpx;border-radius:50%;display:flex;align-items:center;justify-content:center;background:#ffdd94;color:#376047;font-size:23rpx;font-weight:900}.kicker{display:block;margin-top:28rpx;font-size:18rpx;letter-spacing:3rpx;color:#cce4d2}.title{display:block;margin-top:10rpx;font-size:46rpx;font-weight:850}.subtitle{display:block;margin-top:13rpx;width:82%;font-size:21rpx;line-height:1.6;color:#d7e8da}.stars{position:absolute;right:35rpx;top:34rpx;color:#f7e98f}.stars text{margin-left:8rpx;font-size:28rpx}.join-card{margin-top:24rpx;padding:32rpx;border-radius:42rpx;background:white;border:1rpx solid #e1eadf;box-shadow:0 15rpx 42rpx rgba(45,83,55,.08)}.field-head{display:flex;align-items:center;gap:17rpx}.field-icon{width:62rpx;height:62rpx;border-radius:21rpx;display:flex;align-items:center;justify-content:center;font-size:29rpx}.field-icon.green{background:#ddf1da;color:#2d8550}.field-icon.lilac{background:#ece9f8;color:#6f62a3}.field-head view:last-child text:first-child{display:block;font-size:26rpx;font-weight:850}.field-head view:last-child text:last-child{display:block;font-size:18rpx;color:#8b958e;margin-top:4rpx}.code-inputs{position:relative;display:grid;grid-template-columns:repeat(6,1fr);gap:10rpx;margin-top:24rpx}.code-inputs input{position:absolute;inset:0;opacity:0;z-index:2;height:88rpx}.code-box{height:86rpx;border:2rpx solid #dfe8dd;border-radius:19rpx;background:#f6f9f4;display:flex;align-items:center;justify-content:center;font-size:30rpx;font-weight:900;color:#235039}.code-box.active{border-color:#45a366;background:#edf8e9;box-shadow:0 0 0 5rpx rgba(69,163,102,.08)}.divider{height:2rpx;background:#eef2ed;margin:31rpx 0}.identity{display:flex;align-items:center;gap:16rpx;margin-top:20rpx;padding:17rpx 20rpx;border-radius:22rpx;background:#f3f8f1;color:#27382d;font-size:23rpx;font-weight:800}.identity view{width:54rpx;height:54rpx;border-radius:18rpx;background:#dff0d8;color:#2c8050;display:flex;align-items:center;justify-content:center}.join-button{height:92rpx;margin-top:29rpx;border-radius:29rpx;background:linear-gradient(135deg,#214b35,#347e4f);color:white;font-size:26rpx;font-weight:850;box-shadow:0 16rpx 32rpx rgba(33,75,53,.2)}.safe-note{display:flex;gap:12rpx;padding:25rpx 12rpx 0;color:#76817a;font-size:18rpx;line-height:1.6}.safe-note text:first-child{font-size:23rpx}
</style>
