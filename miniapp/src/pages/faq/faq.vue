<template>
  <view class="page"><text class="title">常见问题</text><text class="subtitle">关于创建、协作和行程确认的常见疑问</text><view v-for="item in questions" :key="item.q" class="card" @click="item.open=!item.open"><view><text>{{ item.q }}</text><text>{{ item.open ? '−' : '+' }}</text></view><text v-if="item.open" class="answer">{{ item.a }}</text></view></view>
</template>
<script setup lang="ts">import { reactive } from 'vue'; const questions=reactive([
{q:'为什么每个人都要填写需求？',a:'系统会分别记录成员的时间、预算、兴趣和限制，避免群聊中较安静的成员被忽略。',open:true},
{q:'AI最多会生成几版行程？',a:'最多三版。第三版仍有异议时，由发起人组织协商；先确认行程或由发起人直接锁定，再按需人工编辑。原确认不代表成员接受人工修改后的安排。',open:false},
{q:'删除旅行会影响其他成员吗？',a:'不会。已结束或已解散旅行的删除只进入你自己的回收站，14天内可以恢复。',open:false},
{q:'谁可以解散旅行小队？',a:'只有发起人可以。解散后停止邀请、收集需求和AI规划，但成员仍可查看已有记录。',open:false},
{q:'为什么修改后还要重新校验？',a:'时间、路线和预算会互相影响，重新校验可以避免人工修改产生新的冲突。',open:false}
])</script>
<style scoped>.page{min-height:100vh;padding:38rpx 32rpx;background:linear-gradient(180deg,#eaf7e5,#f8fbf6);color:#1d2c22}.title{display:block;font-size:48rpx;font-weight:900}.subtitle{display:block;margin:10rpx 0 28rpx;font-size:23rpx;color:#7c8880}.card{margin-bottom:16rpx;padding:27rpx;border-radius:30rpx;background:white;border:1rpx solid #e1e9df}.card>view{display:flex;justify-content:space-between;gap:20rpx;font-size:26rpx;font-weight:800}.card>view text:last-child{font-size:34rpx;color:#3f9560}.answer{display:block;margin-top:18rpx;padding-top:18rpx;border-top:1rpx solid #edf1ec;font-size:22rpx;line-height:1.65;color:#69766e}</style>
