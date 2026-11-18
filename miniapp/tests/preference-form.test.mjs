import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { test } from 'node:test'
import { runInNewContext } from 'node:vm'
import { compileScript, parse } from '@vue/compiler-sfc'
import ts from 'typescript'

const require = createRequire(import.meta.url)
const filename = new URL('../src/pages/preference/preference.vue', import.meta.url)
const { descriptor } = parse(readFileSync(filename, 'utf8'))
const script = compileScript(descriptor, { id: 'preference-form-test' }).content
const { outputText } = ts.transpileModule(script, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
})

async function mountPreference(record, template) {
  const writes = []
  const toasts = []
  const exports = {}
  let load
  const imports = {
    vue: require('vue'),
    '@dcloudio/uni-app': { onLoad: (callback) => { load = callback }, onHide() {}, onShow() {}, onUnload() {} },
    '../../services/modules/auth': { ensureLogin: async () => {} },
    '../../services/modules/trips': { tripApi: { get: async () => ({
      status: 'collecting', start_date: '2027-01-15', start_time: '10:00', end_date: '2027-01-16', end_time: '17:00',
    }) } },
    '../../services/modules/preferences': { preferenceApi: {
      getMine: async () => record,
      saveMine: async (_trip, payload) => { writes.push(payload); return payload },
    } },
    '../../services/planning-status': { canCollectPreferences: () => true },
  }
  runInNewContext(outputText, {
    exports,
    require: (name) => { assert.ok(imports[name], name); return imports[name] },
    uni: { showToast: ({ title }) => toasts.push(title), getStorageSync: () => template },
    setTimeout() {},
  })
  const page = exports.default.setup({}, { expose() {} })
  await load({ tripId: 'test-trip' })
  return { page, writes, toasts }
}

test('resaving a legacy preference carries through the participation window and accessibility needs', async () => {
  const { page, writes } = await mountPreference({
    budget: 450, pace: 'balanced', submitted: true, walking_limit_minutes: 0,
    available_from: '2027-01-15T10:20', available_until: '2027-01-16 16:10',
    accessibility_needs: '需要无台阶入口。',
  })
  page.form.note = '修改其他字段'
  await page.save(true)
  assert.equal(writes.length, 1)
  assert.equal(writes[0].available_from, '2027-01-15 10:20')
  assert.equal(writes[0].available_until, '2027-01-16 16:10')
  assert.equal(writes[0].accessibility_needs, '需要无台阶入口。')
  assert.equal(writes[0].walking_limit_minutes, 0)
})

test('a template does not overwrite trip-specific bounds or accessibility text', async () => {
  const { page, writes } = await mountPreference({
    budget: 450, pace: 'balanced', submitted: true, walking_limit_minutes: null,
    available_from: '2027-01-15 13:00', available_until: null,
    accessibility_needs: '无障碍电梯',
  }, { budgetText: '500', form: { pace: 'relaxed', note: '模板备注' } })
  page.applyTemplate()
  await page.save(true)
  assert.equal(writes.length, 1)
  assert.equal(writes[0].budget, 500)
  assert.equal(writes[0].walking_limit_minutes, null)
  assert.equal(writes[0].available_from, '2027-01-15 13:00')
  assert.equal(writes[0].available_until, null)
  assert.equal(writes[0].accessibility_needs, '无障碍电梯')
})

test('a bound can be added from the trip defaults and explicitly cleared', async () => {
  const { page, writes } = await mountPreference(null)
  const [from, until] = page.availabilityFields
  page.changeAvailability(from, 'time', { detail: { value: '11:00' } })
  page.changeAvailability(until, 'date', { detail: { value: '2027-01-16' } })
  page.accessibilityNeeds.value = '需要电梯'
  await page.save(false)
  assert.equal(writes[0].available_from, '2027-01-15 11:00')
  assert.equal(writes[0].available_until, '2027-01-16 17:00')
  assert.equal(writes[0].accessibility_needs, '需要电梯')
  page.clearAvailability(from.value)
  page.clearAvailability(until.value)
  page.accessibilityNeeds.value = ''
  await page.save(false)
  assert.equal(writes[1].available_from, null)
  assert.equal(writes[1].available_until, null)
  assert.equal(writes[1].accessibility_needs, null)
})

test('an inverted or zero-length window is rejected before the save request', async () => {
  const { page, writes, toasts } = await mountPreference(null)
  const [from, until] = page.availabilityFields
  page.changeAvailability(from, 'date', { detail: { value: '2027-01-16' } })
  page.changeAvailability(until, 'date', { detail: { value: '2027-01-15' } })
  await page.save(false)
  page.changeAvailability(until, 'date', { detail: { value: '2027-01-16' } })
  page.changeAvailability(until, 'time', { detail: { value: '10:00' } })
  await page.save(false)
  assert.equal(writes.length, 0)
  assert.deepEqual(toasts, ['最晚离开时间须晚于最早参加时间', '最晚离开时间须晚于最早参加时间'])
})

test('no dietary restrictions is exclusive and legacy data keeps specific requirements', async () => {
  const { page, writes } = await mountPreference({
    budget: 450, pace: 'balanced', submitted: true,
    dietary_restrictions: ['无特殊要求', '花生过敏'],
  })
  assert.deepEqual(Array.from(page.form.dietary_restrictions), ['花生过敏'])
  page.toggleDietary('无特殊要求')
  assert.deepEqual(Array.from(page.form.dietary_restrictions), ['无特殊要求'])
  page.toggleDietary('海鲜过敏')
  page.toggleDietary('不吃辣')
  await page.save(true)
  assert.deepEqual(Array.from(writes[0].dietary_restrictions), ['海鲜过敏', '不吃辣'])
})
