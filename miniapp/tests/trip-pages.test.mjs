import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { runInNewContext } from 'node:vm'
import { compileScript, parse } from '@vue/compiler-sfc'
import ts from 'typescript'
import * as vue from 'vue'

function transpile(source) {
  return ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText
}

const progress = {}
const progressSource = new URL('../src/services/trip-progress.ts', import.meta.url)
runInNewContext(transpile(readFileSync(progressSource, 'utf8')), { exports: progress })

function trip(id, overrides = {}) {
  return {
    id,
    title: '项目旅行',
    status: 'collecting',
    start_date: '2099-08-01',
    start_time: '09:00',
    end_date: '2099-08-02',
    end_time: '18:00',
    cities: [{ city: '佛山' }],
    members: [{ id: 'owner', nickname: '发起人', submitted: true }],
    organizer_id: 'owner',
    ...overrides,
  }
}

async function loadPage(name, list) {
  const filename = new URL(`../src/pages/${name}/${name}.vue`, import.meta.url)
  const { descriptor } = parse(readFileSync(filename, 'utf8'))
  const code = transpile(compileScript(descriptor, { id: name }).content)
  const exports = {}
  const routes = []
  let show
  const imports = {
    vue: { ...vue, onMounted() {}, onUnmounted() {} },
    '@dcloudio/uni-app': { onShow(callback) { show = callback }, onHide() {}, onUnload() {} },
    '../../components/AppHeader.vue': {},
    '../../services/modules/auth': { ensureLogin: async () => ({ id: 'owner' }) },
    '../../services/modules/trips': { tripApi: { list } },
    '../../services/request': {},
    '../../services/trip-progress': progress,
  }
  runInNewContext(code, {
    exports,
    require(id) { assert.ok(Object.hasOwn(imports, id), id); return imports[id] },
    uni: { navigateTo: ({ url }) => routes.push(url), setStorageSync() {} },
    setInterval() { return 1 },
    clearInterval() {},
  })
  const page = exports.default.setup({}, { expose() {} })
  await show()
  return { page, routes }
}

test('home shows the latest planning failure even when the room returns to collecting', async () => {
  let latest = trip('retry-trip', { latest_planning_status: 'failed' })
  const { page, routes } = await loadPage('index', async () => [latest])
  assert.equal(page.activeProgress.value.label, '生成未完成')
  assert.match(page.activeProgress.value.description, /上次生成未完成/)
  assert.equal(page.activeProgress.value.action, '查看原因')
  page.openCurrentTrip(page.activeProgress.value.destination)
  assert.deepEqual(routes, ['/pages/room/room?tripId=retry-trip'])

  latest = trip('retry-trip', { status: 'planning', latest_planning_status: 'running' })
  await page.refreshHome()
  assert.equal(page.activeProgress.value.label, '正在生成 V1')
  latest = trip('retry-trip', { status: 'reviewing', latest_planning_status: 'completed', published_version: 1 })
  await page.refreshHome()
  assert.equal(page.activeProgress.value.label, 'V1 已发布')
  assert.equal(page.activeProgress.value.destination, 'plan')
})

test('travel searches keep the account-wide totals and count displayed matches separately', async () => {
  const { page } = await loadPage('travel', async () => [
    trip('first'),
    trip('second', { title: '昆明旅行', cities: [{ city: '昆明' }] }),
    trip('ended', { start_date: '2000-01-01', end_date: '2000-01-02' }),
  ])
  page.keyword.value = ' 佛山 '
  assert.equal(page.trips.value.length, 3)
  assert.equal(page.allGroups.value.upcoming.length, 2)
  assert.equal(page.groupedTrips.value.upcoming.length, 1)
  assert.equal(page.groupedTrips.value.ended.length, 1)
  assert.equal(page.visibleCount.value, 2)
  page.keyword.value = '不存在的城市'
  assert.equal(page.visibleCount.value, 0)
  assert.equal(page.trips.value.length, 3)
  page.keyword.value = '   '
  assert.equal(page.query.value, '')
  assert.equal(page.visibleCount.value, 3)
})
