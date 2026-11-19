import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { runInNewContext } from 'node:vm'
import { compileScript, parse } from '@vue/compiler-sfc'
import ts from 'typescript'
import * as vue from 'vue'

const { descriptor } = parse(readFileSync(new URL('../src/pages/plan/plan.vue', import.meta.url), 'utf8'))
const code = ts.transpileModule(compileScript(descriptor, { id: 'plan-feedback-input' }).content, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText
const clone = (value) => JSON.parse(JSON.stringify(value))
const input = (value) => ({ detail: { value } })

async function mountPlan(t, options = {}) {
  const userId = options.userId || 'u1'
  const server = options.server || {
    plan: { id: 'p1', trip_id: 't1', version: 1, days: [], warnings: [] },
    trip: { id: 't1', status: 'reviewing', current_version: 1, end_date: '2099-01-01',
      organizer_id: 'other', members: [{ id: 'u1' }, { id: 'u2' }] },
    feedbacks: {
      u1: { plan_id: 'p1', version: 1, user_id: 'u1', decision: 'needs_changes',
        content: '已保存的意见', node_id: null, updated_at: '2026-11-19T00:00:00Z' },
      u2: { plan_id: 'p1', version: 1, user_id: 'u2', decision: 'accept',
        content: null, node_id: null, updated_at: '2026-11-19T00:00:00Z' },
    },
    beforeRead: null,
  }
  const feedback = { mine: vue.ref(null), overview: vue.ref(null), loaded: vue.ref(false),
    refreshing: vue.ref(false), busy: vue.ref(false), error: vue.ref(''), overviewError: vue.ref(''),
    resume: async () => {
      feedback.refreshing.value = true
      feedback.mine.value = clone(server.feedbacks[userId])
      feedback.loaded.value = true
      feedback.refreshing.value = false
    },
    pause() {}, submit: async (payload) => {
      submissions += 1
      const saved = { ...clone(payload), user_id: userId, version: server.plan.version,
        updated_at: `2026-11-19T01:00:${String(submissions).padStart(2, '0')}Z` }
      server.feedbacks[userId] = saved
      return clone(saved)
    },
  }
  const hooks = {}, timers = new Map()
  let reads = 0, submissions = 0, nextTimer = 0
  const imports = {
    vue,
    '@dcloudio/uni-app': Object.fromEntries(['onLoad', 'onShow', 'onHide', 'onUnload']
      .map((name) => [name, (callback) => { hooks[name] = callback }])),
    '../../services/api-error': { ApiError: class extends Error {} },
    '../../services/modules/auth': { ensureLogin: async () => ({ id: userId }) },
    '../../services/modules/trips': { tripApi: { get: async () => clone(server.trip) } },
    '../../services/modules/plans': { planApi: {
      listVersions: async () => ({ versions: [{ plan_id: server.plan.id, version: server.plan.version }], manual_revision: 0 }),
      getCurrent: async () => {
        reads += 1
        if (server.beforeRead) await server.beforeRead()
        return { trip_id: 't1', version: server.plan.version, plan: clone(server.plan), manual_revision: 0 }
      },
    } },
    '../../services/modules/decisions': { decisionApi: {} },
    '../../services/planning-status': { canEditConfirmedPlan: () => false, getPlanStage: () => null },
    '../../composables/useFeedback': { useFeedback: () => feedback },
    '../../composables/useRevisionRun': { useRevisionRun: () => ({ run: vue.ref(null), pendingRequest: vue.ref(null),
      busy: vue.ref(false), refreshing: vue.ref(false), error: vue.ref(''), isActive: vue.ref(false), pause() {} }) },
    '../../composables/usePlanConfirmation': { usePlanConfirmation: () => ({ busy: vue.ref(false), error: vue.ref(''), pause() {} }) },
    '../../composables/usePlanWarnings': { usePlanWarnings: () => ({ warningGroups: vue.ref([]), expandedWarningGroups: vue.ref([]), toggleWarningGroup() {} }) },
    '../../services/plan-history': { validateVersionOverview: () => true,
      getSelectedVersionEntry: (overview) => overview.versions.at(-1), getConfirmationSummary: () => null },
    '../../services/plan-cost': {},
  }
  const exports = {}
  runInNewContext(code, {
    exports,
    require(name) { assert.ok(Object.hasOwn(imports, name), name); return imports[name] },
    uni: { getStorageSync() {} },
    setInterval(callback, delay) {
      assert.equal(delay, 5000)
      const id = ++nextTimer
      timers.set(id, callback)
      return id
    },
    clearInterval(id) { timers.delete(id) },
  })
  const scope = vue.effectScope()
  const page = scope.run(() => exports.default.setup({}, { expose() {} }))
  t.after(() => { hooks.onUnload(); scope.stop() })
  hooks.onLoad({ tripId: 't1' })
  hooks.onShow()
  await page.refreshPlan()
  return { page, server, feedback, hooks, timers, reads: () => reads, submissions: () => submissions,
    tick() { for (const callback of timers.values()) callback() } }
}

test('polling pauses throughout focused Chinese input and resumes after blur without losing the draft', async (t) => {
  const h = await mountPlan(t)
  h.page.focusFeedback()
  h.page.updateContent(input('不希望太赶'))
  const before = h.reads()
  h.tick(); h.tick(); h.tick()
  await vue.nextTick()
  assert.equal(h.reads(), before)
  assert.equal(h.page.formLocked.value, false)
  assert.equal(h.page.draftContent.value, '不希望太赶')

  h.page.blurFeedback(input('不希望太赶，下午留出休息时间'))
  h.tick()
  await h.page.refreshPlan()
  assert.equal(h.reads(), before + 1)
  assert.equal(h.page.draftContent.value, '不希望太赶，下午留出休息时间')
  assert.equal(h.page.draftDirty.value, true)
})

test('a read already in flight cannot disable the textarea or restore saved text during IME composition', async (t) => {
  const h = await mountPlan(t)
  let release
  const pending = new Promise((resolve) => { release = resolve })
  h.server.beforeRead = () => pending
  h.tick()
  assert.equal(h.page.refreshing.value, true)
  assert.equal(h.page.formLocked.value, false)
  assert.equal(h.page.canSubmitFeedback.value, false)
  h.page.focusFeedback()
  h.server.feedbacks.u1.content = '其他页面保存的意见'
  h.server.feedbacks.u1.updated_at = '2026-11-19T00:01:00Z'
  release()
  await h.page.refreshPlan()
  assert.equal(h.page.draftContent.value, '已保存的意见')
  h.page.updateContent(input('不想去重复的景点'))
  assert.equal(h.page.draftContent.value, '不想去重复的景点')
  assert.equal(h.page.formLocked.value, false)
  assert.equal(h.page.draftStale.value, true)
  assert.equal(h.page.canSubmitFeedback.value, false)
})

test('submitting, confirmed trips and initial feedback loading still lock feedback editing', async (t) => {
  const h = await mountPlan(t)
  h.feedback.loaded.value = false
  assert.equal(h.page.formLocked.value, true)
  h.feedback.loaded.value = true
  h.page.pageAction.value = 'feedback'
  h.page.updateContent(input('不能覆盖'))
  assert.equal(h.page.draftContent.value, '已保存的意见')
  h.page.pageAction.value = ''
  h.server.trip.status = 'confirmed'
  await h.page.refreshPlan()
  assert.equal(h.page.formLocked.value, true)
})

test('feedback submission still checks the latest plan version before sending a draft', async (t) => {
  const h = await mountPlan(t)
  h.page.updateContent(input('请调整下午的安排'))
  h.server.plan = { ...h.server.plan, id: 'p2', version: 2 }
  h.server.trip.current_version = 2
  await h.page.saveFeedback()
  assert.equal(h.submissions(), 0)
  assert.match(h.page.actionMessage.value, /新版本.*未提交/)
})

test('leaving the page clears polling and returning does not retain an old focus lock', async (t) => {
  const h = await mountPlan(t)
  h.page.focusFeedback()
  h.hooks.onHide()
  assert.equal(h.timers.size, 0)
  h.hooks.onShow()
  await h.page.refreshPlan()
  assert.equal(h.timers.size, 1)
  const before = h.reads()
  h.tick()
  await h.page.refreshPlan()
  assert.equal(h.reads(), before + 1)
})

test('one member typing does not pause another member polling or submitting their own feedback', async (t) => {
  const first = await mountPlan(t)
  const second = await mountPlan(t, { server: first.server, userId: 'u2' })
  first.page.focusFeedback()
  first.page.updateContent(input('第一位成员正在输入'))
  const beforeFirst = first.reads(), beforeSecond = second.reads()
  first.tick(); second.tick()
  await second.page.refreshPlan()
  assert.equal(first.reads(), beforeFirst)
  assert.equal(second.reads(), beforeSecond + 1)
  second.page.updateContent(input('第二位成员独立提交'))
  await second.page.saveFeedback()
  assert.equal(second.submissions(), 1)
  assert.equal(first.server.feedbacks.u2.content, '第二位成员独立提交')
  assert.equal(first.server.feedbacks.u1.content, '已保存的意见')
  assert.equal(first.page.draftContent.value, '第一位成员正在输入')
  first.page.blurFeedback(input('第一位成员正在输入'))
  first.tick()
  await first.page.refreshPlan()
  assert.equal(first.reads(), beforeFirst + 1)
  await first.page.saveFeedback()
  assert.equal(first.submissions(), 1)
  assert.equal(first.server.feedbacks.u1.content, '第一位成员正在输入')
  assert.equal(first.server.feedbacks.u2.content, '第二位成员独立提交')
})

test('confirmation on another client while typing is checked before any feedback POST', async (t) => {
  const h = await mountPlan(t)
  h.page.focusFeedback()
  h.page.updateContent(input('尚未提交的意见'))
  h.server.trip.status = 'confirmed'
  h.tick()
  await vue.nextTick()
  await h.page.saveFeedback()
  assert.equal(h.submissions(), 0)
  assert.equal(h.page.formLocked.value, true)
  assert.equal(h.page.draftContent.value, '尚未提交的意见')
  assert.match(h.page.actionMessage.value, /暂不接收反馈/)
})

test('a same-account edit on another client requires acknowledging the saved record before overwrite', async (t) => {
  const first = await mountPlan(t)
  const other = await mountPlan(t, { server: first.server })
  first.page.focusFeedback()
  first.page.updateContent(input('本页面的草稿'))
  other.page.updateContent(input('另一页面先保存'))
  await other.page.saveFeedback()
  first.page.blurFeedback(input('本页面的草稿'))
  await first.page.saveFeedback()
  assert.equal(first.submissions(), 0)
  assert.equal(first.page.draftContent.value, '本页面的草稿')
  assert.equal(first.page.draftStale.value, true)
  assert.equal(first.server.feedbacks.u1.content, '另一页面先保存')
  first.page.acknowledgeSavedFeedback()
  await first.page.saveFeedback()
  assert.equal(first.submissions(), 1)
  assert.equal(first.server.feedbacks.u1.content, '本页面的草稿')
})

test('focusing without editing permits a newer saved record to appear after blur', async (t) => {
  const h = await mountPlan(t)
  h.page.focusFeedback()
  h.server.feedbacks.u1.content = '另一处的新记录'
  h.server.feedbacks.u1.updated_at = '2026-11-19T00:01:00Z'
  await h.page.refreshPlan()
  assert.equal(h.page.draftContent.value, '已保存的意见')
  h.page.blurFeedback(input('已保存的意见'))
  assert.equal(h.page.draftContent.value, '另一处的新记录')
  assert.equal(h.page.draftDirty.value, false)
})
