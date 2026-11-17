<template>
  <view class="page">
    <AppHeader title="我的" />
    <view class="content">
      <view class="profile-card">
        <view class="avatar-button">
          <image v-if="avatarSrc" :src="avatarSrc" mode="aspectFill" />
          <text v-else>{{ avatarFallback }}</text>
        </view>
        <text class="name">{{ user?.nickname || '微信用户' }}</text>
        <text class="gender-label">{{ genderLabel }}</text>
        <button class="edit-button" @click="startEditing">编辑个人资料</button>
        <view class="stats">
          <view><text>{{ stats.total }}</text><text>参与旅行</text></view>
          <view><text>{{ stats.organized }}</text><text>发起旅行</text></view>
          <view><text>{{ stats.ended }}</text><text>已完成</text></view>
        </view>
      </view>

      <view class="menu-card">
        <view class="menu-row" @click="editTemplate"><view class="menu-icon">♡</view><view><text>旅行需求模版</text><text>加入旅行后一键导入，再按需要微调</text></view><text>›</text></view>
        <view class="menu-row" @click="openPage('/pages/recycle/recycle')"><view class="menu-icon">♲</view><view><text>回收站</text><text>删除的旅行保留14天，可随时恢复</text></view><text>›</text></view>
        <view class="menu-row" @click="openPage('/pages/faq/faq')"><view class="menu-icon">?</view><view><text>常见问题</text><text>查看创建、协作、反馈和删除规则</text></view><text>›</text></view>
        <view class="menu-row" @click="openPage('/pages/about/about')"><view class="menu-icon">✦</view><view><text>关于智游plan</text><text>产品介绍、使用流程与功能说明</text></view><text>›</text></view>
        <view class="menu-row logout-row" @click="signOut"><view class="menu-icon">↪</view><view><text>{{ signingOut ? '正在退出…' : '退出登录' }}</text><text>保留账号资料和旅行记录，退出后可重新登录</text></view><text>›</text></view>
        <view v-if="developmentMode" class="menu-row" @click="signOut"><view class="menu-icon">⇄</view><view><text>切换测试身份</text><text>退出后可新建测试身份，或切回本机已有身份</text></view><text>›</text></view>
      </view>
    </view>

    <view v-if="editing" class="modal-mask" @click="editing=false">
      <view class="edit-sheet" @click.stop>
        <text class="sheet-title">编辑个人资料</text>
        <button class="sheet-avatar" open-type="chooseAvatar" @chooseavatar="chooseAvatar">
          <image v-if="avatarSrc" :src="avatarSrc" mode="aspectFill" />
          <text v-else>{{ avatarFallback }}</text><view>更换</view>
        </button>
        <input v-model="nicknameDraft" type="nickname" maxlength="20" placeholder="请输入昵称" />
        <text class="gender-title">性别</text>
        <view class="gender-options">
          <button v-for="option in genderOptions" :key="option.value" :class="{ active: genderDraft === option.value }" @click="genderDraft = option.value">{{ option.label }}</button>
        </view>
        <view class="sheet-actions"><button @click="editing=false">取消</button><button class="save" :loading="saving" @click="saveNickname">保存</button></view>
      </view>
    </view>

    <view v-if="templateEditing" class="modal-mask" @click="templateEditing=false">
      <view class="edit-sheet template-sheet" @click.stop>
        <text class="sheet-title">旅行需求模版</text>
        <textarea v-model="templateDraft" maxlength="500" placeholder="例如：预算1500元；适中节奏；喜欢美食和博物馆；不吃辣；连续步行不超过60分钟。" />
        <text class="template-count">{{ templateDraft.length }}/500</text>
        <view class="sheet-actions"><button @click="templateEditing=false">取消</button><button class="save" @click="saveTemplate">保存模版</button></view>
      </view>
    </view>
  </view>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import AppHeader from '../../components/AppHeader.vue'
import { ensureLogin, getAuthMode, isExplicitlyLoggedOut, logout } from '../../services/modules/auth'
import { tripApi } from '../../services/modules/trips'
import { userApi } from '../../services/modules/users'
import { resolveAssetUrl } from '../../services/request'
import type { User } from '../../types/user'

const user = ref<User | null>(null)
const signingOut = ref(false)
const developmentMode = ref(false)
const editing = ref(false)
const saving = ref(false)
const uploading = ref(false)
const templateEditing = ref(false)
const templateDraft = ref('')
const nicknameDraft = ref('')
const genderDraft = ref<User['gender']>(null)
const genderOptions = [
  { label: '女', value: 'female' as const },
  { label: '男', value: 'male' as const },
]
const stats = reactive({ total: 0, organized: 0, ended: 0 })
function editTemplate() {
  templateDraft.value = String(uni.getStorageSync('preferenceTemplateNote') || '')
  templateEditing.value = true
}

function saveTemplate() {
    const text = templateDraft.value.trim()
    const budget = text.match(/预算\D*(\d+)/)?.[1] || ''
    const walk = Number(text.match(/步行\D*(\d+)/)?.[1] || 60)
    const pace = text.includes('轻松') ? 'relaxed' : text.includes('充实') || text.includes('紧凑') ? 'packed' : 'balanced'
    const interests = ['自然风景','历史文化','博物馆','摄影打卡','美食','购物','亲子','夜游'].filter((item) => text.includes(item))
    const dietary = ['素食','清真','不吃辣','海鲜过敏','花生过敏'].filter((item) => text.includes(item))
    uni.setStorageSync('preferenceTemplateNote', text)
    uni.setStorageSync('preferenceTemplate', { budgetText: budget, form: { pace, interests, walking_limit_minutes: walk, dietary_restrictions: dietary, note: text } })
    templateEditing.value = false
    uni.showToast({ title: '模版已保存', icon: 'success' })
}

function openPage(url: string) { uni.navigateTo({ url }) }

function signOut() {
  if (signingOut.value || saving.value || uploading.value) return
  uni.showModal({
    title: '退出登录', content: '退出后将停止当前账号的同步，账号资料和旅行记录会保留。',
    success: async (result) => {
      if (!result.confirm || signingOut.value) return
      signingOut.value = true
      const pendingLogout = logout()
      user.value = null
      stats.total = stats.organized = stats.ended = 0
      editing.value = templateEditing.value = false
      uni.reLaunch({ url: '/pages/login/login' })
      const resultLogout = await pendingLogout
      if (!resultLogout.revoked && isExplicitlyLoggedOut()) uni.showToast({ title: '已退出本机登录，网络恢复后请重新登录', icon: 'none' })
      signingOut.value = false
    },
  })
}

const avatarSrc = computed(() => resolveAssetUrl(user.value?.avatar_url))
const avatarFallback = computed(() => (user.value?.nickname || '旅').slice(0, 1))
const genderLabel = computed(() => {
  const labels: Record<Exclude<NonNullable<User['gender']>, null>, string> = {
    female: '女', male: '男',
  }
  return user.value?.gender ? labels[user.value.gender] : ''
})

function startEditing() {
  nicknameDraft.value = user.value?.nickname === '微信用户' ? '' : user.value?.nickname || ''
  genderDraft.value = user.value?.gender || null
  editing.value = true
}

async function saveNickname() {
  const nickname = nicknameDraft.value.trim()
  if (!nickname) {
    uni.showToast({ title: '请输入昵称', icon: 'none' })
    return
  }
  if (!genderDraft.value) {
    uni.showToast({ title: '请选择性别', icon: 'none' })
    return
  }
  saving.value = true
  try {
    user.value = await userApi.update(nickname, genderDraft.value)
    editing.value = false
    uni.showToast({ title: '昵称已保存', icon: 'success' })
  } catch (error) {
    uni.showToast({ title: error instanceof Error ? error.message : '保存失败', icon: 'none' })
  } finally {
    saving.value = false
  }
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
  const avatarPath = event.detail.avatarUrl
  if (!avatarPath || uploading.value) return
  uploading.value = true
  uni.showLoading({ title: '正在保存头像' })
  try {
    const dataUrl = await fileToDataUrl(avatarPath)
    user.value = await userApi.uploadAvatar(dataUrl)
    uni.showToast({ title: '头像已更新', icon: 'success' })
  } catch (error) {
    uni.showToast({ title: error instanceof Error ? error.message : '头像上传失败', icon: 'none' })
  } finally {
    uni.hideLoading()
    uploading.value = false
  }
}

onShow(async () => {
  try {
    await ensureLogin()
    const [profile, trips] = await Promise.all([userApi.me(), tripApi.list()])
    user.value = profile
    getAuthMode().then((mode) => { developmentMode.value = mode === 'development' }).catch(() => { developmentMode.value = false })
    stats.total = trips.length
    stats.organized = trips.filter((trip) => trip.organizer_id === profile.id).length
    const now = Date.now()
    stats.ended = trips.filter((trip) => {
      const endAt = new Date(`${trip.end_date || trip.start_date}T${trip.end_time || '23:59'}:00`).getTime()
      return endAt < now || trip.status === 'confirmed'
    }).length
  } catch (error) {
    uni.showToast({ title: error instanceof Error ? error.message : '个人资料加载失败', icon: 'none' })
  }
})
</script>

<style scoped>
.page{min-height:100vh;background:linear-gradient(180deg,#eaf7e5,#f7faf5 540rpx);color:#1d2c22}.content{padding:8rpx 30rpx 60rpx}.profile-card{padding:34rpx 30rpx 30rpx;border-radius:44rpx;background:linear-gradient(145deg,#214b35,#4a9662);color:white;text-align:center;box-shadow:0 24rpx 60rpx rgba(35,86,51,.2)}.avatar-button{position:relative;width:126rpx;height:126rpx;margin:0 auto;padding:0;border:7rpx solid rgba(255,255,255,.45);border-radius:40rpx;background:#e6f4dd;color:#28533a;display:flex;align-items:center;justify-content:center;overflow:hidden;font-size:44rpx;font-weight:900}.avatar-button image{width:100%;height:100%;border-radius:33rpx}.name{display:block;font-size:37rpx;font-weight:900;margin-top:18rpx}.gender-label{display:block;margin-top:5rpx;font-size:21rpx;color:#d7e8da}.edit-button{width:auto;margin:16rpx auto 0;padding:8rpx 24rpx;border-radius:99rpx;background:rgba(255,255,255,.14);color:white;font-size:21rpx}.stats{display:grid;grid-template-columns:repeat(3,1fr);margin-top:26rpx;padding-top:24rpx;border-top:1rpx solid rgba(255,255,255,.18)}.stats view{border-right:1rpx solid rgba(255,255,255,.18)}.stats view:last-child{border:0}.stats text:first-child{display:block;font-size:32rpx;font-weight:900}.stats text:last-child{display:block;font-size:20rpx;color:#cfe2d3;margin-top:3rpx}.menu-card{margin-top:22rpx;padding:8rpx 28rpx;border-radius:38rpx;background:white;border:1rpx solid #e1e9df;box-shadow:0 12rpx 36rpx rgba(42,78,51,.07)}.menu-row{display:grid;grid-template-columns:68rpx 1fr auto;gap:15rpx;align-items:center;padding:24rpx 0;border-bottom:1rpx solid #edf1ec}.menu-row:last-child{border:0}.menu-icon{width:64rpx;height:64rpx;border-radius:21rpx;background:#e7f3e3;color:#2e8050;display:flex;align-items:center;justify-content:center;font-size:30rpx}.menu-row>view:nth-child(2) text:first-child{display:block;font-size:26rpx;font-weight:800}.menu-row>view:nth-child(2) text:last-child{display:block;font-size:21rpx;line-height:1.4;color:#8a958d;margin-top:4rpx}.menu-row>text{font-size:40rpx;color:#899b8e}.modal-mask{position:fixed;z-index:20;inset:0;background:rgba(16,34,23,.42);display:flex;align-items:flex-end}.edit-sheet{width:100%;box-sizing:border-box;padding:34rpx 32rpx calc(34rpx + env(safe-area-inset-bottom));border-radius:42rpx 42rpx 0 0;background:white}.sheet-title{display:block;font-size:33rpx;font-weight:900}.sheet-avatar{position:relative;width:120rpx;height:120rpx;margin:24rpx auto 0;padding:0;border-radius:38rpx;background:#e6f4dd;overflow:visible;display:flex;align-items:center;justify-content:center}.sheet-avatar image{width:100%;height:100%;border-radius:38rpx}.sheet-avatar>view{position:absolute;right:-18rpx;bottom:-8rpx;padding:6rpx 10rpx;border-radius:14rpx;background:#3f9560;color:white;font-size:18rpx}.edit-sheet input{height:88rpx;margin-top:24rpx;padding:0 22rpx;border:2rpx solid #dfe9dd;border-radius:24rpx;background:#f7faf5;font-size:24rpx}.gender-title{display:block;margin-top:24rpx;font-size:24rpx;font-weight:800}.gender-options{display:grid;grid-template-columns:repeat(2,1fr);gap:12rpx;margin-top:12rpx}.gender-options button{height:70rpx;margin:0;padding:0;border-radius:20rpx;background:#edf3eb;color:#526158;font-size:22rpx;display:flex;align-items:center;justify-content:center}.gender-options button.active{background:#dff1d8;color:#246b43;border:2rpx solid #67ae7d;font-weight:800}.sheet-actions{display:grid;grid-template-columns:1fr 1fr;gap:14rpx;margin-top:22rpx}.sheet-actions button{height:78rpx;margin:0;border-radius:24rpx;background:#edf3eb;color:#526158;font-size:23rpx;display:flex;align-items:center;justify-content:center}.sheet-actions .save{background:#214b35;color:white;font-weight:800}.template-sheet textarea{width:100%;height:300rpx;box-sizing:border-box;margin-top:24rpx;padding:22rpx;border:2rpx solid #dfe9dd;border-radius:24rpx;background:#f7faf5;font-size:24rpx;line-height:1.6}.template-count{display:block;margin-top:8rpx;text-align:right;font-size:19rpx;color:#8b958e}
</style>
