import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { build } from 'vite'

let loaded
export function loadApi() {
  loaded ||= (async () => {
    const result = await build({
      root: fileURLToPath(new URL('../', import.meta.url)),
      configFile: false,
      envFile: false,
      logLevel: 'silent',
      define: { 'import.meta.env.VITE_API_BASE_URL': JSON.stringify('http://api.test') },
      build: {
        write: false,
        minify: false,
        lib: { entry: fileURLToPath(new URL('./fixtures/api-entry.ts', import.meta.url)), formats: ['es'] },
      },
    })
    const outputs = Array.isArray(result) ? result : [result]
    const bundle = outputs.flatMap((item) => item.output).find((item) => item.type === 'chunk' && item.isEntry)
    assert.ok(bundle, 'API test entry was bundled')
    return import(`data:text/javascript;base64,${Buffer.from(bundle.code).toString('base64')}`)
  })()
  return loaded
}
