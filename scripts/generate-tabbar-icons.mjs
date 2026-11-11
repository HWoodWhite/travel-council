import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const scriptDir = path.dirname(fileURLToPath(import.meta.url))
const projectDir = path.resolve(scriptDir, '..')
const requireFromMiniapp = createRequire(path.join(projectDir, 'miniapp/package.json'))
const { PNG } = requireFromMiniapp('pngjs')
const outputDir = path.join(projectDir, 'miniapp/src/static/tabbar')
const size = 64
const scale = 4
const canvasSize = size * scale

const colors = {
  normal: [154, 168, 159, 255],
  active: [63, 168, 102, 255],
}

function createCanvas() {
  return new Uint8Array(canvasSize * canvasSize * 4)
}

function paintPixel(canvas, x, y, color) {
  x = Math.round(x)
  y = Math.round(y)
  if (x < 0 || y < 0 || x >= canvasSize || y >= canvasSize) return
  const index = (y * canvasSize + x) * 4
  canvas[index] = color[0]
  canvas[index + 1] = color[1]
  canvas[index + 2] = color[2]
  canvas[index + 3] = color[3]
}

function disk(canvas, cx, cy, radius, color) {
  const minX = Math.floor(cx - radius)
  const maxX = Math.ceil(cx + radius)
  const minY = Math.floor(cy - radius)
  const maxY = Math.ceil(cy + radius)
  const radiusSquared = radius * radius
  for (let y = minY; y <= maxY; y += 1) {
    for (let x = minX; x <= maxX; x += 1) {
      if ((x - cx) ** 2 + (y - cy) ** 2 <= radiusSquared) paintPixel(canvas, x, y, color)
    }
  }
}

function line(canvas, x1, y1, x2, y2, width, color) {
  const dx = x2 - x1
  const dy = y2 - y1
  const steps = Math.max(Math.abs(dx), Math.abs(dy), 1)
  const radius = width / 2
  for (let index = 0; index <= steps; index += 1) {
    const ratio = index / steps
    disk(canvas, x1 + dx * ratio, y1 + dy * ratio, radius, color)
  }
}

function polyline(canvas, points, width, color, close = false) {
  for (let index = 0; index < points.length - 1; index += 1) {
    line(canvas, ...points[index], ...points[index + 1], width, color)
  }
  if (close) line(canvas, ...points.at(-1), ...points[0], width, color)
}

function roundedRect(canvas, x, y, width, height, radius, strokeWidth, color) {
  line(canvas, x + radius, y, x + width - radius, y, strokeWidth, color)
  line(canvas, x + radius, y + height, x + width - radius, y + height, strokeWidth, color)
  line(canvas, x, y + radius, x, y + height - radius, strokeWidth, color)
  line(canvas, x + width, y + radius, x + width, y + height - radius, strokeWidth, color)
  const segments = 18
  const corners = [
    [x + radius, y + radius, Math.PI, Math.PI * 1.5],
    [x + width - radius, y + radius, Math.PI * 1.5, Math.PI * 2],
    [x + width - radius, y + height - radius, 0, Math.PI * 0.5],
    [x + radius, y + height - radius, Math.PI * 0.5, Math.PI],
  ]
  for (const [cx, cy, start, end] of corners) {
    let previous = [cx + Math.cos(start) * radius, cy + Math.sin(start) * radius]
    for (let step = 1; step <= segments; step += 1) {
      const angle = start + ((end - start) * step) / segments
      const next = [cx + Math.cos(angle) * radius, cy + Math.sin(angle) * radius]
      line(canvas, ...previous, ...next, strokeWidth, color)
      previous = next
    }
  }
}

function circleOutline(canvas, cx, cy, radius, width, color) {
  const points = Array.from({ length: 64 }, (_, index) => {
    const angle = (Math.PI * 2 * index) / 64
    return [cx + Math.cos(angle) * radius, cy + Math.sin(angle) * radius]
  })
  polyline(canvas, points, width, color, true)
}

function drawIcon(name, color) {
  const canvas = createCanvas()
  const s = scale
  const w = 4.5 * s
  if (name === 'home') {
    polyline(canvas, [[12*s,30*s],[32*s,12*s],[52*s,30*s]], w, color)
    polyline(canvas, [[13*s,29*s],[13*s,53*s],[51*s,53*s],[51*s,29*s]], w, color)
    polyline(canvas, [[25*s,53*s],[25*s,39*s],[39*s,39*s],[39*s,53*s]], w, color)
  }
  if (name === 'travel') {
    roundedRect(canvas, 10*s, 20*s, 44*s, 34*s, 8*s, w, color)
    polyline(canvas, [[24*s,20*s],[24*s,15*s],[27*s,11*s],[37*s,11*s],[40*s,15*s],[40*s,20*s]], w, color)
    line(canvas, 11*s, 34*s, 53*s, 34*s, w, color)
    line(canvas, 22*s, 30*s, 22*s, 39*s, w, color)
    line(canvas, 42*s, 30*s, 42*s, 39*s, w, color)
  }
  if (name === 'todo') {
    roundedRect(canvas, 12*s, 9*s, 40*s, 46*s, 8*s, w, color)
    polyline(canvas, [[21*s,26*s],[26*s,31*s],[36*s,20*s]], w, color)
    polyline(canvas, [[21*s,43*s],[25*s,47*s],[33*s,38*s]], w, color)
    line(canvas, 39*s, 27*s, 46*s, 27*s, w, color)
    line(canvas, 39*s, 44*s, 46*s, 44*s, w, color)
  }
  if (name === 'profile') {
    circleOutline(canvas, 32*s, 22*s, 11*s, w, color)
    const points = Array.from({ length: 33 }, (_, index) => {
      const ratio = index / 32
      const x = 13 + 38 * ratio
      const y = 55 - 17 * Math.sin(Math.PI * ratio)
      return [x*s, y*s]
    })
    polyline(canvas, points, w, color)
  }
  return canvas
}

function downsample(canvas) {
  const png = new PNG({ width: size, height: size, colorType: 6 })
  for (let y = 0; y < size; y += 1) {
    for (let x = 0; x < size; x += 1) {
      let alpha = 0
      let red = 0
      let green = 0
      let blue = 0
      for (let sy = 0; sy < scale; sy += 1) {
        for (let sx = 0; sx < scale; sx += 1) {
          const source = (((y * scale + sy) * canvasSize) + x * scale + sx) * 4
          const pixelAlpha = canvas[source + 3] / 255
          alpha += pixelAlpha
          red += canvas[source] * pixelAlpha
          green += canvas[source + 1] * pixelAlpha
          blue += canvas[source + 2] * pixelAlpha
        }
      }
      const target = (y * size + x) * 4
      const samples = scale * scale
      png.data[target + 3] = Math.round((alpha / samples) * 255)
      if (alpha > 0) {
        png.data[target] = Math.round(red / alpha)
        png.data[target + 1] = Math.round(green / alpha)
        png.data[target + 2] = Math.round(blue / alpha)
      }
    }
  }
  return PNG.sync.write(png)
}

fs.mkdirSync(outputDir, { recursive: true })
for (const name of ['home', 'travel', 'todo', 'profile']) {
  for (const state of ['normal', 'active']) {
    const suffix = state === 'active' ? '-active' : ''
    const buffer = downsample(drawIcon(name, colors[state]))
    fs.writeFileSync(path.join(outputDir, `${name}${suffix}.png`), buffer)
  }
}

console.log('Generated 8 tab bar icons in miniapp/src/static/tabbar')
