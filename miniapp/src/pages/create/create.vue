<template>
  <view class="page">
    <view class="hero">
      <view class="hero-copy">
        <text class="hero-kicker">START A NEW JOURNEY</text>
        <text class="hero-title">把想去的地方
连成一段旅程</text>
        <text class="hero-subtitle">先填写基础信息，邀请成员后再各自提交偏好。</text>
      </view>
      <view class="map-art" aria-hidden="true">
        <view class="sun">✦</view>
        <view class="route-line route-one" />
        <view class="route-line route-two" />
        <view class="pin pin-one"><text>●</text></view>
        <view class="pin pin-two"><text>●</text></view>
        <view class="pin pin-three"><text>●</text></view>
      </view>
    </view>

    <view class="step-row">
      <view class="step active"><text>1</text><text>基础信息</text></view>
      <view class="step-line" />
      <view class="step"><text>2</text><text>邀请成员</text></view>
      <view class="step-line" />
      <view class="step"><text>3</text><text>收集偏好</text></view>
    </view>

    <view class="form-card">
      <view class="section-head">
        <view class="section-icon mint">✎</view>
        <view><text class="section-title">给旅行起个名字</text><text class="section-tip">成员会在邀请卡片上看到它</text></view>
      </view>
      <view class="input-shell">
        <input v-model="form.title" maxlength="30" placeholder="例如：我们的广佛顺周末之旅" />
        <text>{{ form.title.length }}/30</text>
      </view>
    </view>

    <view class="form-card">
      <view class="section-head">
        <view class="section-icon peach">📅</view>
        <view><text class="section-title">旅行从什么时候开始和结束？</text><text class="section-tip">指全体可参加集体行程的时间，不含个人往返交通</text></view>
      </view>

      <view class="datetime-row">
        <view class="datetime-label start"><text>开始</text><text>集合后</text></view>
        <view class="datetime-fields">
          <picker mode="date" :value="form.start_date" :start="today" @change="onStartDateChange">
            <view class="datetime-picker"><text :class="!form.start_date && 'placeholder'">{{ formattedStartDate }}</text><text>›</text></view>
          </picker>
          <picker mode="time" :value="form.start_time" @change="onStartTimeChange">
            <view class="datetime-picker"><text>◷</text><text>{{ form.start_time }}</text><text>›</text></view>
          </picker>
        </view>
      </view>

      <view class="datetime-divider"><view /><text>旅程持续 {{ tripDurationText }}</text><view /></view>

      <view class="datetime-row">
        <view class="datetime-label end"><text>结束</text><text>解散前</text></view>
        <view class="datetime-fields">
          <picker mode="date" :value="form.end_date" :start="form.start_date || today" @change="onEndDateChange">
            <view class="datetime-picker"><text :class="!form.end_date && 'placeholder'">{{ formattedEndDate }}</text><text>›</text></view>
          </picker>
          <picker mode="time" :value="form.end_time" @change="onEndTimeChange">
            <view class="datetime-picker"><text>◷</text><text>{{ form.end_time }}</text><text>›</text></view>
          </picker>
        </view>
      </view>
    </view>

    <view class="form-card">
      <view class="section-head">
        <view class="section-icon green">⌖</view>
        <view><text class="section-title">想去哪些城市？</text><text class="section-tip">只代表想去，不代表游览顺序，最多 5 座</text></view>
      </view>

      <view class="city-options">
        <button v-for="city in presetCities" :key="city" :class="['city-chip', selectedCities.includes(city) && 'selected']" @click="toggleCity(city)">
          <text>{{ selectedCities.includes(city) ? '✓' : '＋' }}</text>{{ city }}
        </button>
      </view>

      <view class="custom-city">
        <input v-model="customCity" maxlength="60" placeholder="输入多个城市时请用空格分隔" @confirm="addCustomCities" />
        <button @click="addCustomCities">添加</button>
      </view>

      <view v-if="selectedCities.length" class="selected-preview">
        <view class="selected-head"><text>已选城市</text><text>{{ selectedCities.length }}/5 · 顺序待规划</text></view>
        <view class="selected-list">
          <button v-for="city in selectedCities" :key="city" @click="toggleCity(city)">{{ city }} <text>×</text></button>
        </view>
      </view>
    </view>

    <view class="privacy-note"><text>🔒</text><text>成员加入后分别填写自己的需求；其他成员只能看到提交状态，不会直接修改你的内容。</text></view>

    <button class="create-button" :loading="submitting" :disabled="submitting" @click="submit">
      {{ submitting ? '正在创建旅行…' : '创建旅行并邀请成员' }}
    </button>
  </view>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { ensureLogin, getCachedUser } from '../../services/modules/auth'
import { tripApi } from '../../services/modules/trips'

const formatDate = (date: Date) => {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

const today = formatDate(new Date())
const presetCities = ['广州', '佛山', '顺德', '深圳', '珠海', '惠州']
// 高德地图 API 无法调取港澳地图信息，港澳一律不允许作为城市输入
const BLOCKED_CITIES = new Set(['香港', '澳门', '中国香港', '中国澳门', 'hong kong', 'hongkong', 'macau', 'macao'])
const selectedCities = ref<string[]>([])
const customCity = ref('')
const submitting = ref(false)
const form = reactive({
  title: '',
  start_date: '',
  start_time: '09:00',
  end_date: '',
  end_time: '18:00',
  organizer_nickname: '',
})

function displayDate(value: string, placeholder: string) {
  if (!value) return placeholder
  const [year, month, day] = value.split('-')
  return `${year} 年 ${Number(month)} 月 ${Number(day)} 日`
}

const formattedStartDate = computed(() => displayDate(form.start_date, '选择开始日期'))
const formattedEndDate = computed(() => displayDate(form.end_date, '选择结束日期'))
const tripDurationText = computed(() => {
  if (!form.start_date || !form.end_date) return '待选择'
  const start = new Date(`${form.start_date}T00:00:00`)
  const end = new Date(`${form.end_date}T00:00:00`)
  const days = Math.floor((end.getTime() - start.getTime()) / 86400000) + 1
  return days > 0 ? `${days} 天` : '时间有误'
})

function onStartDateChange(event: { detail: { value: string } }) {
  form.start_date = event.detail.value
  if (!form.end_date || form.end_date < form.start_date) form.end_date = form.start_date
}

function onEndDateChange(event: { detail: { value: string } }) {
  form.end_date = event.detail.value
}

function onStartTimeChange(event: { detail: { value: string } }) {
  form.start_time = event.detail.value
}

function onEndTimeChange(event: { detail: { value: string } }) {
  form.end_time = event.detail.value
}

function toggleCity(city: string) {
  const index = selectedCities.value.indexOf(city)
  if (index >= 0) {
    selectedCities.value.splice(index, 1)
    return
  }
  if (selectedCities.value.length >= 5) {
    uni.showToast({ title: '一次旅行最多选择 5 座城市', icon: 'none' })
    return
  }
  selectedCities.value.push(city)
}

function addCustomCities() {
  const cities = [...new Set(customCity.value.trim().split(/\s+/).filter(Boolean))]
  if (!cities.length) return
  const isBlocked = (city: string) => BLOCKED_CITIES.has(city.trim().toLowerCase())
  const rejected = cities.filter(isBlocked)
  const allowed = cities.filter((city) => !isBlocked(city))
  const newCities = allowed.filter((city) => !selectedCities.value.includes(city))
  const availableCount = 5 - selectedCities.value.length
  selectedCities.value.push(...newCities.slice(0, availableCount))
  customCity.value = ''
  if (rejected.length) {
    uni.showToast({ title: '香港、澳门暂不支持（无地图数据）', icon: 'none' })
  } else if (newCities.length > availableCount) {
    uni.showToast({ title: '最多保留前 5 座城市', icon: 'none' })
  } else if (!newCities.length) {
    uni.showToast({ title: '输入的城市已经添加过了', icon: 'none' })
  }
}

function validate() {
  if (!form.title.trim()) return '请给旅行起个名字'
  if (!form.start_date) return '请选择开始日期'
  if (!form.end_date) return '请选择结束日期'
  const startAt = new Date(`${form.start_date}T${form.start_time}:00`).getTime()
  const endAt = new Date(`${form.end_date}T${form.end_time}:00`).getTime()
  if (endAt <= startAt) return '结束时间必须晚于开始时间'
  if (Number(tripDurationText.value.replace(' 天', '')) > 5) return '当前最多支持 5 天旅行'
  if (!selectedCities.value.length) return '请至少选择一座城市'
  if (!form.organizer_nickname.trim()) return '请输入发起人昵称'
  return ''
}

async function submit() {
  const message = validate()
  if (message) {
    uni.showToast({ title: message, icon: 'none' })
    return
  }

  submitting.value = true
  try {
    await ensureLogin()
    const trip = await tripApi.create({
      title: form.title.trim(),
      start_date: form.start_date,
      start_time: form.start_time,
      end_date: form.end_date,
      end_time: form.end_time,
      cities: selectedCities.value,
      organizer_nickname: form.organizer_nickname.trim(),
    })
    uni.setStorageSync('currentTripId', trip.id)
    uni.showToast({ title: '旅行创建成功', icon: 'success' })
    setTimeout(() => {
      uni.redirectTo({ url: `/pages/room/room?tripId=${trip.id}` })
    }, 500)
  } catch {
    uni.showModal({
      title: '创建失败',
      content: '请确认后端已经运行，然后再试一次。',
      showCancel: false,
    })
  } finally {
    submitting.value = false
  }
}

onShow(async () => {
  try {
    const user = getCachedUser() || await ensureLogin()
    if (!form.organizer_nickname && user.nickname !== '微信用户') {
      form.organizer_nickname = user.nickname
    }
  } catch {
    // 登录会在提交时再次尝试，不阻塞用户先填写表单。
  }
})
</script>

<style scoped>
.page{min-height:100vh;padding:28rpx 30rpx calc(54rpx + env(safe-area-inset-bottom));background:linear-gradient(180deg,#eaf7e5 0,#f7fbf4 440rpx,#f8faf6 100%);color:#1c2b22}.hero{min-height:290rpx;display:flex;position:relative;overflow:hidden;border-radius:48rpx;padding:38rpx;background:linear-gradient(135deg,#214b35,#4d9f66);box-shadow:0 28rpx 70rpx rgba(40,95,57,.2);color:white}.hero-copy{width:62%;position:relative;z-index:2}.hero-kicker{display:block;font-size:17rpx;letter-spacing:2.5rpx;color:#cce9d3}.hero-title{display:block;font-size:43rpx;line-height:1.22;font-weight:800;margin-top:18rpx}.hero-subtitle{display:block;font-size:20rpx;line-height:1.6;color:#d8eade;margin-top:15rpx}.map-art{position:absolute;right:0;top:0;width:42%;height:100%;background:radial-gradient(circle at 75% 15%,rgba(255,245,177,.25) 0 22rpx,transparent 23rpx),linear-gradient(145deg,rgba(255,255,255,.08),transparent);border-radius:50% 0 0 50%}.sun{position:absolute;right:26rpx;top:22rpx;font-size:38rpx;color:#f8e993}.route-line{position:absolute;height:5rpx;background:rgba(228,247,227,.45);transform-origin:left;border-radius:99rpx}.route-one{width:105rpx;left:18rpx;top:105rpx;transform:rotate(24deg)}.route-two{width:86rpx;left:80rpx;top:155rpx;transform:rotate(-34deg)}.pin{position:absolute;width:38rpx;height:48rpx;border-radius:22rpx 22rpx 22rpx 3rpx;transform:rotate(-45deg);display:flex;align-items:center;justify-content:center;background:#dff5cf;box-shadow:0 8rpx 16rpx rgba(0,0,0,.14)}.pin text{font-size:13rpx;color:#3e8c58;transform:rotate(45deg)}.pin-one{left:18rpx;top:79rpx}.pin-two{left:107rpx;top:121rpx;background:#ffde9a}.pin-three{right:24rpx;top:76rpx;background:#f4b7a9}.suitcase{position:absolute;right:36rpx;bottom:27rpx;width:62rpx;height:56rpx;border-radius:17rpx;background:#f6f1dd;color:#31523d;display:flex;align-items:center;justify-content:center;font-size:30rpx;box-shadow:0 12rpx 24rpx rgba(0,0,0,.16)}.step-row{display:flex;align-items:flex-start;padding:32rpx 8rpx 26rpx}.step{width:120rpx;text-align:center;color:#9aa49d}.step text:first-child{width:44rpx;height:44rpx;border-radius:50%;display:flex;align-items:center;justify-content:center;margin:0 auto;background:#dfe7dd;font-size:20rpx;font-weight:800}.step text:last-child{display:block;font-size:18rpx;margin-top:8rpx}.step.active{color:#2d8051}.step.active text:first-child{background:#2f9459;color:white;box-shadow:0 7rpx 18rpx rgba(47,148,89,.25)}.step-line{flex:1;height:3rpx;background:#dce5da;margin-top:21rpx}.form-card{background:rgba(255,255,255,.94);border:1rpx solid #e4ede1;border-radius:38rpx;padding:30rpx;margin-bottom:20rpx;box-shadow:0 14rpx 38rpx rgba(45,83,55,.07)}.form-card.compact{padding-bottom:24rpx}.section-head{display:flex;align-items:center;gap:18rpx;margin-bottom:24rpx}.section-icon{width:64rpx;height:64rpx;border-radius:22rpx;display:flex;align-items:center;justify-content:center;font-size:30rpx;font-weight:800}.section-icon.mint{background:#dff2d6;color:#2f8050}.section-icon.peach{background:#fff0dd;color:#bd7431}.section-icon.green{background:#daf0e1;color:#22764a}.section-icon.lilac{background:#ece9f8;color:#675d9d}.section-title{display:block;font-size:27rpx;font-weight:800}.section-tip{display:block;font-size:19rpx;color:#89948c;margin-top:5rpx}.input-shell{display:flex;align-items:center;border:2rpx solid #e3ebe0;background:#f7faf5;border-radius:24rpx;padding:0 22rpx}.input-shell:focus-within{border-color:#62ae79;background:white}.input-shell input{height:90rpx;flex:1;font-size:24rpx}.input-shell>text{font-size:17rpx;color:#a3ada5}.select-row{display:flex;align-items:center;justify-content:space-between;padding:22rpx;border-radius:24rpx;background:#f4f8f2;border:2rpx solid #e3ebe0}.select-label{display:block;font-size:18rpx;color:#8a958d}.select-value{display:block;font-size:25rpx;font-weight:750;margin-top:6rpx}.select-value.placeholder{color:#a7afa9;font-weight:500}.arrow{font-size:44rpx;color:#62806b}.field-label{display:block;font-size:20rpx;color:#7e8a82;margin:26rpx 2rpx 13rpx}.day-options{display:grid;grid-template-columns:repeat(5,1fr);gap:10rpx}.day-option{margin:0;padding:15rpx 0;border-radius:20rpx;background:#eef3ec;color:#758078;line-height:1.15}.day-option text:first-child{font-size:28rpx;font-weight:800}.day-option text:last-child{font-size:17rpx;margin-left:3rpx}.day-option.selected{background:#214b35;color:white;box-shadow:0 10rpx 23rpx rgba(33,75,53,.18)}.city-options{display:flex;flex-wrap:wrap;gap:13rpx}.city-chip{width:auto;margin:0;padding:14rpx 20rpx;border-radius:99rpx;background:#f0f5ee;color:#536159;font-size:21rpx;border:2rpx solid transparent}.city-chip text{margin-right:6rpx;color:#83a08b}.city-chip.selected{background:#e1f3de;border-color:#65ae78;color:#246f46;font-weight:750}.city-chip.selected text{color:#2f9459}.custom-city{display:flex;gap:12rpx;margin-top:19rpx}.custom-city input{height:76rpx;flex:1;padding:0 20rpx;border-radius:22rpx;background:#f7faf5;border:2rpx dashed #d8e5d5;font-size:21rpx}.custom-city button{width:110rpx;margin:0;border-radius:22rpx;background:#e3f1df;color:#2a7549;font-size:21rpx;font-weight:800}.route-preview{margin-top:24rpx;padding:20rpx;border-radius:25rpx;background:linear-gradient(135deg,#eff8ec,#f8fbf6)}.route-label{display:block;font-size:18rpx;color:#7f8c83;margin-bottom:14rpx}.route-cities{display:flex;align-items:center;overflow:hidden}.route-city{display:flex;align-items:center;gap:7rpx;min-width:0}.route-city text:first-child{width:30rpx;height:30rpx;flex:0 0 auto;border-radius:50%;background:#3f9c5e;color:white;display:flex;align-items:center;justify-content:center;font-size:15rpx}.route-city text:last-child{font-size:20rpx;font-weight:750;white-space:nowrap}.route-arrow{color:#92aa98;margin:0 9rpx;font-size:23rpx}.privacy-note{display:flex;gap:13rpx;padding:7rpx 12rpx 24rpx;color:#748078;font-size:19rpx;line-height:1.55}.privacy-note text:first-child{font-size:23rpx}.create-button{height:96rpx;border-radius:30rpx;background:linear-gradient(135deg,#214b35,#347f50);color:white;font-size:27rpx;font-weight:800;box-shadow:0 18rpx 36rpx rgba(33,75,53,.22)}.create-button[disabled]{opacity:.7}
.date-explanation{display:flex;gap:12rpx;margin-top:14rpx;padding:17rpx 18rpx;border-radius:20rpx;background:#fff7e8;color:#806b48;font-size:18rpx;line-height:1.5}.date-explanation text:first-child{font-size:24rpx;color:#b98132}.period-options{display:grid;grid-template-columns:repeat(4,1fr);gap:9rpx}.period-option{margin:0;padding:14rpx 4rpx;border-radius:20rpx;background:#f0f4ee;color:#78827b;line-height:1.2}.period-option text{display:block}.period-option text:first-child{font-size:27rpx}.period-option text:nth-child(2){font-size:20rpx;font-weight:800;margin-top:5rpx}.period-option text:last-child{font-size:14rpx;margin-top:4rpx}.period-option.selected{background:#214b35;color:white;box-shadow:0 9rpx 20rpx rgba(33,75,53,.18)}.selected-preview{margin-top:22rpx;padding:19rpx;border-radius:24rpx;background:linear-gradient(135deg,#eff8ec,#f8fbf6)}.selected-head{display:flex;justify-content:space-between;font-size:18rpx;color:#7d8a81}.selected-head text:first-child{font-weight:800;color:#4f5f54}.selected-list{display:flex;flex-wrap:wrap;gap:10rpx;margin-top:13rpx}.selected-list button{width:auto;margin:0;padding:10rpx 15rpx;border-radius:99rpx;background:white;color:#2d7048;font-size:19rpx;border:1rpx solid #dce9d9}.selected-list button text{margin-left:5rpx;color:#91a297}
.datetime-row{display:grid;grid-template-columns:94rpx 1fr;gap:15rpx;align-items:stretch}.datetime-label{border-radius:22rpx;display:flex;flex-direction:column;align-items:center;justify-content:center;color:white}.datetime-label.start{background:#2f9459}.datetime-label.end{background:#506b59}.datetime-label text:first-child{font-size:22rpx;font-weight:850}.datetime-label text:last-child{font-size:15rpx;opacity:.72;margin-top:4rpx}.datetime-fields{display:grid;grid-template-columns:1.45fr .8fr;gap:10rpx}.datetime-picker{height:82rpx;display:grid;grid-template-columns:auto 1fr auto;gap:9rpx;align-items:center;padding:0 17rpx;border-radius:22rpx;background:#f4f8f2;border:2rpx solid #e3ebe0;color:#25372c}.datetime-picker text:first-child{font-size:23rpx}.datetime-picker text:nth-child(2){font-size:20rpx;font-weight:750}.datetime-picker text:nth-child(2).placeholder{color:#9aa49d;font-weight:500}.datetime-picker text:last-child{font-size:32rpx;color:#7b9282}.datetime-divider{display:flex;align-items:center;gap:12rpx;margin:15rpx 8rpx;color:#7b897f;font-size:17rpx}.datetime-divider view{height:2rpx;background:#e0e9dd;flex:1}
</style>
