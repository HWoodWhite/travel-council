<template>
  <view class="page">
    <view class="safe-top" />
    <view class="header">
      <view>
        <text class="eyebrow">TRAVEL COUNCIL</text>
        <text class="title">一起计划\n下一段旅程</text>
      </view>
      <view class="avatar">旅</view>
    </view>

    <view class="hero">
      <text class="hero-label">NEXT JOURNEY · 4 DAYS</text>
      <text class="hero-title">广佛顺\n城市漫游计划</text>
      <text class="hero-copy">3 座城市 · 5 位成员\n让每个人的期待都被看见</text>
      <view class="route">
        <text>广州</text><view class="line"/><text>佛山</text><view class="line"/><text>顺德</text>
      </view>
    </view>

    <view class="actions">
      <button class="action dark" @click="openRoom">
        <text class="action-icon">＋</text><text class="action-title">创建旅行</text><text class="action-copy">进入可运行演示房间</text>
      </button>
      <button class="action" @click="showJoinTip">
        <text class="action-icon light">⌁</text><text class="action-title">加入小队</text><text class="action-copy">邀请码功能由成员 A 开发</text>
      </button>
    </view>

    <view class="section-head"><text>当前开发目标</text><text class="green">最小闭环</text></view>
    <view class="goal-card">
      <view class="goal-icon">✓</view>
      <view class="goal-copy"><text class="goal-title">前后端已经可以连接</text><text class="goal-text">进入房间后，点击按钮即可从 FastAPI 获取多城市候选行程。</text></view>
    </view>
  </view>
</template>

<script setup lang="ts">
const openRoom = () => uni.navigateTo({ url: '/pages/room/room' })
const showJoinTip = () => uni.showToast({ title: '该功能等待成员开发', icon: 'none' })
</script>

<style scoped>
.page{min-height:100vh;padding:0 34rpx 60rpx;background:linear-gradient(180deg,#eef8e9,#fbfdf9)}
.safe-top{height:calc(var(--status-bar-height) + 28rpx)}
.header{display:flex;justify-content:space-between;align-items:center;margin:28rpx 0 36rpx}.eyebrow{display:block;font-size:20rpx;color:#6d786f;letter-spacing:3rpx}.title{display:block;margin-top:10rpx;font-size:56rpx;line-height:1.12;font-weight:800}.avatar{width:84rpx;height:84rpx;border-radius:30rpx;background:#20352a;color:white;display:flex;align-items:center;justify-content:center;font-weight:800;box-shadow:0 16rpx 40rpx rgba(32,53,42,.22)}
.hero{position:relative;overflow:hidden;border-radius:56rpx;background:linear-gradient(135deg,#264a36,#51a66c);color:white;padding:42rpx;box-shadow:0 30rpx 70rpx rgba(45,104,64,.22)}.hero::after{content:'✦';position:absolute;right:36rpx;top:32rpx;font-size:130rpx;color:rgba(255,255,255,.12)}.hero-label{display:block;font-size:20rpx;opacity:.68;letter-spacing:2rpx}.hero-title{display:block;font-size:50rpx;line-height:1.15;font-weight:800;margin-top:16rpx}.hero-copy{display:block;font-size:24rpx;line-height:1.65;opacity:.75;margin-top:14rpx}.route{display:flex;align-items:center;gap:14rpx;margin-top:38rpx;font-size:22rpx}.route text{padding:12rpx 18rpx;border-radius:99rpx;background:rgba(255,255,255,.14)}.line{flex:1;height:2rpx;background:rgba(255,255,255,.4)}
.actions{display:grid;grid-template-columns:1fr 1fr;gap:20rpx;margin-top:24rpx}.action{margin:0;padding:28rpx;border-radius:42rpx;background:white;text-align:left;box-shadow:0 14rpx 44rpx rgba(48,93,61,.10);line-height:1.2}.action.dark{background:#202924;color:white}.action-icon{width:68rpx;height:68rpx;border-radius:24rpx;background:#36453a;display:flex;align-items:center;justify-content:center;font-size:38rpx}.action-icon.light{background:#dff3c9;color:#244d32}.action-title{display:block;font-size:28rpx;font-weight:800;margin-top:26rpx}.action-copy{display:block;font-size:19rpx;color:#8a958d;margin-top:10rpx}.dark .action-copy{color:#b8c5bb}
.section-head{display:flex;justify-content:space-between;font-size:30rpx;font-weight:800;margin:42rpx 4rpx 20rpx}.green{font-size:22rpx;color:#35a867}.goal-card{display:flex;gap:22rpx;align-items:center;padding:26rpx;background:white;border-radius:40rpx;box-shadow:0 14rpx 44rpx rgba(48,93,61,.08)}.goal-icon{width:74rpx;height:74rpx;border-radius:26rpx;background:#dff3c9;color:#2e8c55;display:flex;align-items:center;justify-content:center;font-size:34rpx}.goal-copy{flex:1}.goal-title{display:block;font-size:27rpx;font-weight:800}.goal-text{display:block;font-size:21rpx;color:#6d786f;line-height:1.55;margin-top:7rpx}
</style>
