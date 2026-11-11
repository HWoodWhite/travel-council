<script setup lang="ts">
import { onHide, onLaunch, onShow } from '@dcloudio/uni-app'
import { ensureLogin, isProfileComplete, POST_ONBOARDING_ROUTE_KEY } from './services/modules/auth'
import { tripApi } from './services/modules/trips'

let membershipTimer: ReturnType<typeof setInterval> | null = null
let membershipSyncing = false
let lastRemovedTripId = ''

async function syncMemberships() {
  if (membershipSyncing) return
  membershipSyncing = true
  try {
    await ensureLogin()
    const trips = await tripApi.list()
    const activeIds = trips.map((trip) => trip.id)
    const activeSet = new Set(activeIds)
    uni.$emit('membership-trips-updated', activeIds)

    const pages = getCurrentPages() as Array<{ route?: string; options?: Record<string, string> }>
    const current = pages[pages.length - 1]
    const pageTripId = String(current?.options?.tripId || '')
    const guardedRoutes = ['pages/room/room', 'pages/preference/preference', 'pages/plan/plan']
    if (pageTripId && guardedRoutes.includes(current?.route || '') && !activeSet.has(pageTripId)) {
      uni.removeStorageSync('currentTripId')
      if (lastRemovedTripId !== pageTripId) {
        lastRemovedTripId = pageTripId
        uni.showToast({ title: '你已不在这场旅行中', icon: 'none' })
      }
      setTimeout(() => uni.switchTab({ url: '/pages/travel/travel' }), 350)
    } else if (!pageTripId || activeSet.has(pageTripId)) {
      lastRemovedTripId = ''
    }
  } catch {
    // 网络临时失败时保留当前页面，下一轮继续同步。
  } finally {
    membershipSyncing = false
  }
}

function startMembershipSync() {
  if (membershipTimer) clearInterval(membershipTimer)
  syncMemberships()
  membershipTimer = setInterval(syncMemberships, 3000)
}

function stopMembershipSync() {
  if (membershipTimer) clearInterval(membershipTimer)
  membershipTimer = null
}

function launchRoute(options: { path?: string; query?: Record<string, string | number> }) {
  const path = options.path ? `/${options.path}` : '/pages/index/index'
  const query = Object.entries(options.query || {})
    .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`)
    .join('&')
  return query ? `${path}?${query}` : path
}

onLaunch(async (options) => {
  const launchOptions = (options || {}) as { path?: string; query?: Record<string, string | number> }
  try {
    const user = await ensureLogin()
    if (!isProfileComplete(user) && launchOptions.path !== 'pages/onboarding/onboarding') {
      uni.setStorageSync(POST_ONBOARDING_ROUTE_KEY, launchRoute(launchOptions))
      uni.reLaunch({ url: '/pages/onboarding/onboarding' })
    }
  } catch (error) {
    console.warn('Silent login will retry when user data is needed', error)
  }
})

onShow(startMembershipSync)
onHide(stopMembershipSync)
</script>

<style>
page {
  min-height: 100%;
  background: #f4faef;
  color: #17221b;
  font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
  font-size: 24rpx;
}

input, textarea, picker, button {
  font-family: inherit;
}

input, textarea {
  font-size: 24rpx;
}

/* 真机统一可读性基线：小号说明文字不再低于正常阅读尺寸。 */
.subtitle, .description, .tip, .hint, .help, .meta, .developer-note, .sync-tip {
  font-size: 22rpx !important;
  line-height: 1.55;
}

.kicker, .eyebrow, .hero-kicker, .label {
  font-size: 20rpx !important;
}

.task-description, .task-label, .section-tip, .safe-note, .privacy-note,
.footer-tip, .avatar-tip, .field-help {
  font-size: 21rpx !important;
  line-height: 1.5;
}

button::after {
  border: 0;
}
</style>
