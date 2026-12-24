// Orthographic Earth. Display decoration is separate from field sampling.
const PI = Math.PI,
  D = PI / 180,
  TAU = 2 * PI,
  $ = (id) => document.getElementById(id)
const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x))
const wrap = (x) => ((x % 360) + 360) % 360
const size = 128 * 64
function random(seed) {
  return () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
    return seed / 4294967296
  }
}
function canvasFit(c, w, h, d = 1) {
  c.width = Math.round(w * d)
  c.height = Math.round(h * d)
  const g = c.getContext("2d")
  g.setTransform(d, 0, 0, d, 0, 0)
  return g
}
function glow(g, x, y, r, colors) {
  const a = g.createRadialGradient(x, y, 0, x, y, r)
  colors.forEach(([p, c]) => a.addColorStop(p, c))
  g.fillStyle = a
  g.fillRect(x - r, y - r, 2 * r, 2 * r)
}
function space() {
  const c = $("space"),
    w = innerWidth,
    h = innerHeight,
    rng = random(378)
  const g = canvasFit(c, w, h, Math.min(devicePixelRatio, 1.5))
  g.fillStyle = "#04080e"
  g.fillRect(0, 0, w, h)
  glow(g, w * 0.49, h * 0.46, w * 0.57, [
    [0, "#142b42"],
    [0.6, "#0a1726"],
    [1, "#05091100"],
  ])
  // Textured, low-contrast galactic dust, kept behind the instrument.
  g.save()
  g.translate(w * 0.5, h * 0.44)
  g.rotate(-0.42)
  g.scale(1, 0.44)
  for (let j = 0; j < 140; j++) {
    let x = (rng() - 0.5) * w * 0.85,
      y = (rng() + rng() - 0.96) * h * 0.48
    glow(g, x, y, w * (0.03 + rng() * 0.18), [
      [0, "#4164870e"],
      [1, "#1f486600"],
    ])
  }
  g.restore()
  for (let j = 0; j < (w * h) / 570; j++) {
    let x = rng() * w,
      y = rng() * h,
      a = clamp(1.55 - 2.6 * Math.abs(x / w - 0.5))
    let r = 0.23 + Math.pow(rng(), 6) * 0.84
    g.fillStyle = "rgba(193,219,249," + (rng() * 0.77 + 0.15) * a + ")"
    g.beginPath()
    g.arc(x, y, r, 0, TAU)
    g.fill()
    if (r > 0.91)
      glow(g, x, y, 4, [
        [0, "#70bfff55"],
        [1, "#225f9800"],
      ])
  }
}
export const palettes = {
  speed: ["#091e39", "#0c487b", "#0b96bc", "#48e4e8", "#dbecbb", "#ffb651", "#ff6728", "#ffddaa"],
  signed: ["#beeaff", "#269be4", "#135395", "#122337", "#7d3c42", "#f16c37", "#ffe591"],
}
export function palette(speed) {
  let stops = palettes[speed ? "speed" : "signed"].map((s) =>
    [1, 3, 5].map((i) => parseInt(s.slice(i, i + 2), 16)),
  )
  const map = new Float32Array(256 * 3)
  for (let i = 0; i < 256; i++) {
    const q = (i / 255) * (stops.length - 1),
      a = Math.min(stops.length - 2, Math.floor(q))
    for (let k = 0; k < 3; k++) map[i * 3 + k] = stops[a][k] + (stops[a + 1][k] - stops[a][k]) * (q - a)
  }
  return map
}
export function format(x) {
  if (!Number.isFinite(x)) return "—"
  if (!x) return "0"
  return Math.abs(x) >= 1e4 || Math.abs(x) < 0.01
    ? x.toExponential(1)
    : String(+x.toFixed(Math.abs(x) < 1 ? 3 : 2))
}
const coordinate = (lon, lat) =>
  Math.abs(wrap(lon + 180) - 180).toFixed(1) +
  "°" +
  (wrap(lon) > 180 ? "W" : "E") +
  "   " +
  Math.abs(lat).toFixed(1) +
  "°" +
  (lat < 0 ? "S" : "N")

// Horizontal support on the solver's Gaussian grid. Match mkfrcng's
// longitude seam convention and the top-hat boundary of a zonal band.
export function footprint(c, latitudes) {
  const center = wrap(c.lon),
    points = []
  for (const lat of latitudes) {
    const dy = (lat - c.lat) / c.ry
    if (Math.abs(dy) > 1) continue
    for (let i = 0; i < 128; i++) {
      const lon = (i * 360) / 128
      let dx = lon - center
      if (lon < 180 && center + c.rx >= 360) dx += 360
      if (lon > 180 && center - c.rx <= 0) dx -= 360
      const weight = c.forcing === "band" ? 1 : 1 - Math.hypot(dx / c.rx, dy)
      if (weight > 0) points.push([lon, lat, weight])
    }
  }
  return points
}
export class Globe {
  constructor(onPick) {
    this.view = $("viewport")
    this.cx = 0
    this.lon = 128
    this.lat = 26
    this.zoom = 1
    this.grid = true
    this.wind = true
    this.tag = true
    this.picking = false
    this.onPick = onPick
    this.paths = []
    this.field = null
    this.reduced = matchMedia("(prefers-reduced-motion: reduce)")
    this.bind()
    new ResizeObserver(() => this.resize()).observe(this.view)
    space()
    window.addEventListener("resize", space)
    this.animate = (t) => {
      if (
        this.paths.length &&
        !this.still &&
        this.w &&
        !this.reduced.matches &&
        !this.drag &&
        !document.hidden &&
        t - this.last > 32
      ) {
        this.move(t)
        this.last = t
      }
      requestAnimationFrame(this.animate)
    }
    this.last = 0
    requestAnimationFrame(this.animate)
  }
  async load(lat) {
    // Fractional row for the actual Gaussian latitudes, not a regular 2.8125° grid.
    this.rows = new Float32Array(18001)
    for (let i = 0, row = 0; i <= 18000; i++) {
      const y = 90 - i / 100
      while (row < 62 && lat[row + 1] > y) row++
      this.rows[i] = row + clamp((lat[row] - y) / (lat[row] - lat[row + 1]))
    }
    const res = await fetch("/earth.grid")
    if (!res.ok) throw Error("无法载入海岸线与地形")
    const grid = new Uint8Array(await res.arrayBuffer())
    if (grid.length !== 3072 * 1536) throw Error("地形数据尺寸错误")
    this.land = grid
    this.paint()
  }
  resize() {
    this.w = this.view.clientWidth
    this.h = this.view.clientHeight
    const w = this.w,
      h = this.h
    if (!w || !h) return
    this.cx = w / 2
    this.cy = h * 0.51
    const side =
      w > 960 && !document.body.classList.contains("immersive")
        ? Math.max(242, Math.min(0.232 * w, 430))
        : 0
    this.radius = Math.min(w * (side ? 0.295 : 0.436), w / 2 - side, h * 0.439)
    this.dpr = Math.min(2, devicePixelRatio || 1)
    this.base = canvasFit($("earth"), w, h, this.dpr)
    this.flow = canvasFit($("flow"), w, h, this.dpr)
    this.hud = canvasFit($("hud"), w, h, this.dpr)
    this.paint()
  }
  setFrame(data, speed, limit, unit, streaming = false) {
    this.streaming = streaming
    this.field = data
    this.speed = speed
    this.limit = limit
    this.unit = unit
    this.paint()
  }
  target(lon, lat, draft = false) {
    if (!this.picking) {
      this.cursor = null
      this.view.style.cursor = ""
    }
    this.source = Number.isFinite(lon + lat) ? { lon, lat, draft } : null
    this.overlay()
  }
  reset() {
    this.lon = (this.source?.lon ?? 145) - 17
    this.lat = clamp((this.source?.lat ?? 15) + 11, -86, 86)
    this.zoom = this.homeZoom || 1
    this.paint()
  }
  scale(f) {
    this.zoom = clamp(this.zoom * f, 0.7, 3.4)
    this.paint()
  }
  bind() {
    const v = this.view,
      probe = $("probe")
    const pos = (e) => {
      const box = v.getBoundingClientRect()
      return [e.clientX - box.left, e.clientY - box.top]
    }
    v.onpointerdown = (e) => {
      if (this.drag || e.button !== 0) return
      v.setPointerCapture(e.pointerId)
      const [x, y] = pos(e)
      const handle = this.picking && this.handles?.find(([px, py]) => Math.hypot(px - x, py - y) < 15)
      this.drag = { x, y, lon: this.lon, lat: this.lat, id: e.pointerId, moved: false, handle: handle?.[2] }
      this.cursor = null
      probe.hidden = true
    }
    v.onpointermove = (e) => {
      const [x, y] = pos(e),
        d = this.drag
      if (d) {
        if (d.id !== e.pointerId) return
        if (!d.moved && Math.hypot(x - d.x, y - d.y) < 3) return
        d.moved = true
        if (d.handle) {
          const p = this.point(x, y)
          if (p) this.onPick(p, d.handle)
          return
        }
        this.lon = d.lon - (x - d.x) / this.r / D
        this.lat = clamp(d.lat + (y - d.y) / this.r / D, -90, 90)
        this.fastPaint()
        return
      }
      if (this.picking) {
        const p = this.point(x, y)
        const near = this.handles?.some(([px, py]) => Math.hypot(px - x, py - y) < 15)
        v.style.cursor = near ? "move" : "crosshair"
        this.cursor = p && !near ? { x, y, ...p } : null
        this.overlay()
      } else if (e.pointerType !== "touch") this.probe(x, y)
    }
    v.onpointerleave = () => {
      this.cursor = null
      v.style.cursor = ""
      this.overlay()
      probe.hidden = true
    }
    v.onlostpointercapture = (e) => {
      const d = this.drag
      if (!d || d.id !== e.pointerId) return
      this.drag = null
      if (d.moved && !d.handle) this.paint()
    }
    v.onpointerup = (e) => {
      if (!this.drag || this.drag.moved || e.pointerId !== this.drag.id) return
      const [x, y] = pos(e),
        p = this.point(x, y)
      if (p && this.picking && !this.drag.handle) this.onPick(p, "center")
      else if (e.pointerType === "touch") this.probe(x, y)
    }
    v.addEventListener(
      "wheel",
      (e) => {
        e.preventDefault()
        this.zoom = clamp(this.zoom * Math.exp(-e.deltaY * 0.001), 0.7, 3.4)
        this.fastPaint()
        clearTimeout(this.finish)
        this.finish = setTimeout(() => this.paint(), 125)
      },
      { passive: false },
    )
    v.onkeydown = (e) => {
      const a = { ArrowLeft: [-8, 0], ArrowRight: [8, 0], ArrowUp: [0, 8], ArrowDown: [0, -8] }[e.key]
      if (a) {
        e.preventDefault()
        this.lon += a[0]
        this.lat = clamp(this.lat + a[1], -90, 90)
        this.paint()
      }
    }
  }
  fastPaint() {
    if (!this.pending)
      this.pending = requestAnimationFrame(() => {
        this.pending = null
        this.paint(true)
      })
  }
  point(x, y) {
    const a = (x - this.cx) / this.r,
      b = (this.cy - y) / this.r,
      c = 1 - a * a - b * b
    if (!(c >= 0)) return null
    const z = Math.sqrt(c),
      s = Math.sin(this.lat * D),
      t = Math.cos(this.lat * D)
    return {
      lon: wrap(this.lon + Math.atan2(a, z * t - b * s) / D),
      lat: Math.asin(clamp(b * t + z * s, -1, 1)) / D,
    }
  }
  probe(x, y) {
    const p = this.point(x, y),
      el = $("probe")
    if (!p || !this.rows || this.picking) {
      el.hidden = true
      return
    }
    const val = this.sample(p.lon, p.lat, 2 * size)
    el.textContent = coordinate(p.lon, p.lat) + (this.field ? "\n" + format(val) + "  " + this.unit : "")
    el.hidden = false
    el.style.left = clamp(x + 14, 0, this.w - el.offsetWidth - 6) + "px"
    el.style.top = clamp(y + 15, 3, this.h - el.offsetHeight - 6) + "px"
  }
  sample(lon, lat, offset) {
    if (!this.field) return NaN
    const a = lon * (128 / 360),
      b = this.rows[Math.round((90 - lat) * 100)]
    const x = a | 0,
      y = Math.min(62, b | 0),
      i = y * 128 + x + offset,
      j = y * 128 + ((x + 1) & 127) + offset
    const f = this.field,
      fx = a - x,
      fy = b - y
    return (1 - fy) * ((1 - fx) * f[i] + fx * f[j]) + fy * ((1 - fx) * f[i + 128] + fx * f[j + 128])
  }
  paint(fast = false) {
    if (!this.base || !this.radius) return
    if (!fast && this.pending) {
      cancelAnimationFrame(this.pending)
      this.pending = null
    }
    const g = this.base,
      r = (this.r = this.radius * this.zoom),
      cx = this.cx,
      cy = this.cy
    this.paths = []
    this.flow.clearRect(0, 0, this.w, this.h)
    $("probe").hidden = true
    g.clearRect(0, 0, this.w, this.h)
    g.save()
    g.translate(cx, cy)
    this.orbits(g, r)
    // Optical scattering outside the illuminated limb.
    glow(g, 0, 0, r * 1.12, [
      [0, "#0a4263"],
      [0.86, "#167abc99"],
      [0.895, "#1e96ef66"],
      [0.91, "#137cdf29"],
      [1, "#0569ff00"],
    ])
    glow(g, -r * 0.51, -r * 0.79, r * 0.61, [
      [0, "#e8fbffbb"],
      [0.21, "#76cfff48"],
      [1, "#4b89ff00"],
    ])
    g.restore()
    const dim = Math.ceil(
      Math.min(
        fast ? 350 : this.streaming ? 820 : 1550,
        2 * r * (fast ? 0.58 : this.streaming ? 1.08 : Math.max(1.42, this.dpr)),
      ),
    )
    // Camera/terrain lookup is constant over a time series. Recolour only
    // the field when a new model frame arrives.
    const c = (this.surface ??= document.createElement("canvas"))
    const key = [this.lat, this.lon, dim, !!this.land, !!this.rows].join("/")
    if (this.projection?.key !== key) {
      const ctx = canvasFit(c, dim, dim)
      this.projection = { key, ctx, ...this.projectPixels(ctx, dim) }
    }
    const { ctx, lookup, im } = this.projection,
      out = im.data,
      field = this.picking ? null : this.field
    const map = palette(this.speed),
      factor = this.speed ? 255 / this.limit : 127.5 / this.limit
    for (let k = 0, p = 0; k < out.length; k += 4, p += 6) {
      if (!out[k + 3]) continue
      let t = -1
      if (field) {
        const a = lookup[p],
          b = lookup[p + 1],
          x = a | 0,
          y = Math.min(62, b | 0)
        const i = y * 128 + (x & 127) + 2 * size,
          j = y * 128 + ((x + 1) & 127) + 2 * size
        const fx = a - x,
          fy = b - y
        const val =
          (1 - fy) * ((1 - fx) * field[i] + fx * field[j]) +
          fy * ((1 - fx) * field[i + 128] + fx * field[j + 128])
        if (Number.isFinite(val)) t = 3 * Math.round(clamp(val * factor + (this.speed ? 0 : 127.5), 0, 255))
      }
      const shade = lookup[p + 2]
      out[k] = (t < 0 ? 10 : map[t]) * shade + lookup[p + 3]
      out[k + 1] = (t < 0 ? 32 : map[t + 1]) * shade + lookup[p + 4]
      out[k + 2] = (t < 0 ? 53 : map[t + 2]) * shade + lookup[p + 5]
    }
    ctx.putImageData(im, 0, 0)
    g.drawImage(c, cx - r, cy - r, r * 2, r * 2)
    g.save()
    g.translate(cx, cy)
    const rim = g.createLinearGradient(-0.56 * r, -0.84 * r, 0.56 * r, 0.84 * r)
    rim.addColorStop(0, "#f1ffff")
    rim.addColorStop(0.4, "#5fbdfbba")
    rim.addColorStop(1, "#4590b658")
    g.lineWidth = 1.15
    g.strokeStyle = rim
    g.beginPath()
    g.arc(0, 0, r, 0, TAU)
    g.stroke()
    g.restore()
    if (this.grid) this.graticule(g)
    if (!fast && this.wind && field) this.windPaths()
    this.overlay()
  }
  projectPixels(ctx, dim) {
    const land = this.land,
      rows = this.rows,
      im = ctx.createImageData(dim, dim),
      out = im.data
    const lookup = new Float32Array(dim * dim * 6)
    const cb = Math.cos(D * this.lat),
      sb = Math.sin(D * this.lat),
      cl = wrap(this.lon)
    for (let j = 0, k = 0; j < dim; j++) {
      const y = 1 - ((j + 0.5) * 2) / dim
      for (let i = 0; i < dim; i++, k += 4) {
        const x = ((i + 0.5) * 2) / dim - 1,
          q = 1 - x * x - y * y
        if (q < 0) continue
        const z = Math.sqrt(q),
          lat = Math.asin(clamp(y * cb + z * sb, -1, 1)) / D
        const lon = (cl + 360 + Math.atan2(x, z * cb - y * sb) / D) % 360
        let terrain = 0,
          coast = 0,
          dry = 0
        if (land) {
          const addr =
            Math.min(1535, (((90 - lat) * 1536) / 180) | 0) * 3072 +
            (((((lon + 180) % 360) * 3072) / 360) | 0)
          const geo = land[addr],
            stride = Math.max(1, Math.round(850 / dim))
          dry = geo >> 7
          coast =
            ((geo ^ land[addr + stride]) |
              (geo ^ land[addr - stride]) |
              (geo ^ land[addr + 3072 * stride]) |
              (geo ^ land[addr - 3072 * stride])) >>
            7
          terrain = ((geo & 127) - 51) * (dry ? 0.84 : 0.14) + dry * 25
        }
        const light = clamp(0.68 * y - 0.46 * x + 0.64 * z),
          sun = clamp(0.8 * y - 0.55 * x)
        const shade = 0.54 + 0.46 * light,
          edge = 1 - z,
          haze = edge * edge * (0.38 + 0.64 * sun)
        const limb = Math.exp(-q * 49),
          shine = Math.pow(sun, 15) * Math.exp(-q * 4)
        const glow = haze * 61 + limb * (80 + sun * 95) + shine * 117
        const detail = (terrain + coast * 99) * (0.69 + 0.41 * light)
        const p = (k >> 2) * 6
        lookup[p] = (lon * 128) / 360
        lookup[p + 1] = rows ? rows[Math.round((90 - lat) * 100)] : 0
        lookup[p + 2] = shade
        lookup[p + 3] = detail * 0.76 + glow * 0.57 + shine * 89
        lookup[p + 4] = detail * 0.94 + glow * 1.12
        lookup[p + 5] = detail + glow * 1.7 + haze * 39
        out[k + 3] = clamp(q * dim * 0.42) * 255
      }
    }

    return { im, lookup }
  }
  orbits(g, r) {
    g.lineWidth = 0.85
    for (const [tilt, a, b, alpha] of [
      [-0.39, 1.42, 0.53, 0.38],
      [-0.39, 1.46, 0.54, 0.13],
      [0.57, 1.22, 0.72, 0.17],
    ]) {
      g.strokeStyle = "rgba(136,180,212," + alpha + ")"
      g.beginPath()
      g.ellipse(0, 0, r * a, r * b, tilt, 0, TAU)
      g.stroke()
    }
    for (let i = 0; i < 360; i++) {
      let a = i * D,
        x = Math.cos(a),
        y = Math.sin(a)
      if (Math.abs(x) < 0.32) continue
      const major = i % 10 === 0,
        l = major ? 7 : i % 5 === 0 ? 4 : 2
      g.strokeStyle = major ? "#9dc3de99" : "#90bad663"
      g.beginPath()
      g.moveTo(x * (r + 16), y * (r + 16))
      g.lineTo(x * (r + 16 + l), y * (r + 16 + l))
      g.stroke()
    }
    g.strokeStyle = "#7896b63d"
    g.beginPath()
    g.arc(0, 0, r + 11, 0, TAU)
    g.stroke()
    for (const a of [-0.39, PI - 0.39]) {
      const x = Math.cos(a) * r * 1.42,
        y = Math.sin(a) * r * 1.42
      g.fillStyle = "#a8d6ee"
      g.beginPath()
      g.arc(x, y, 2.1, 0, TAU)
      g.fill()
      glow(g, x, y, 9, [
        [0, "#bceaff7d"],
        [1, "#51bcff00"],
      ])
    }
  }
  project(lon, lat) {
    const l = (lon - this.lon) * D,
      b = lat * D,
      t = this.lat * D
    const p = Math.cos(b) * Math.cos(l),
      s = Math.sin(b)
    return [
      this.cx + this.r * Math.cos(b) * Math.sin(l),
      this.cy - this.r * (s * Math.cos(t) - p * Math.sin(t)),
      s * Math.sin(t) + p * Math.cos(t),
    ]
  }
  graticule(g) {
    g.save()
    g.lineWidth = 0.65
    for (let i = -5; i < 24; i++) {
      const parallel = i < 6
      g.beginPath()
      let seen = false
      for (let j = 0; j <= (parallel ? 360 : 180); j += 2) {
        const [x, y, z] = parallel ? this.project(j, i * 15) : this.project(i * 15, j - 90)
        if (z > 0) {
          if (seen) g.lineTo(x, y)
          else g.moveTo(x, y)
        }
        seen = z > 0
      }
      g.strokeStyle = i === 0 ? "#d0e6f686" : "#b4dbfc42"
      g.stroke()
    }
    g.restore()
  }
  windPaths() {
    const rng = random(173),
      r = this.r,
      ctx = this.base,
      paths = this.paths
    const cb = Math.cos(D * this.lat),
      sb = Math.sin(D * this.lat)
    const count = Math.floor(
        (this.density || 1) *
          Math.min(this.streaming ? 1550 : 5400, Math.floor((r * r) / (this.streaming ? 55 : 32))),
      ),
      buckets = Array.from({ length: 5 }, () => new Path2D())
    for (let i = 0; i < count; i++) {
      const a = rng() * TAU,
        dist = r * Math.sqrt(rng())
      let x = this.cx + Math.cos(a) * dist,
        y = this.cy + Math.sin(a) * dist
      const points = [],
        steps = 6 + Math.floor(rng() * 23)
      // Keep seeds stable across adjacent frames, even at missing cells.
      const opacityNoise = rng(),
        offset = rng()
      let rate
      for (let n = 0; n < steps; n++) {
        const pos = this.point(x, y)
        if (!pos || x < 0 || y < 0 || x > this.w || y > this.h) break
        const u = this.sample(pos.lon, pos.lat, 0),
          v = this.sample(pos.lon, pos.lat, size)
        const speed = Math.hypot(u, v)
        if (!(speed > 0.00001)) break
        if (n === 0) rate = clamp(Math.log(1 + speed) / 3.2, 0.06, 1)
        const l = (pos.lon - this.lon) * D,
          s = Math.sin(l),
          c = Math.cos(l),
          b = pos.lat * D
        const step = (0.65 + 1.12 * rate) / speed
        points.push(x, y)
        x += step * (u * c - v * Math.sin(b) * s)
        y -= step * (u * sb * s + v * (cb * Math.cos(b) + sb * Math.sin(b) * c))
      }
      if (points.length < 8) continue
      const bucket = buckets[clamp(Math.floor((rate * 0.6 + 0.4 * opacityNoise) * 5), 0, 4)]
      bucket.moveTo(points[0], points[1])
      for (let j = 2; j < points.length; j += 2) bucket.lineTo(points[j], points[j + 1])
      paths.push({ points, rate, offset })
    }
    ctx.save()
    ctx.lineWidth = 0.76
    ctx.lineCap = "round"
    buckets.forEach((p, i) => {
      ctx.strokeStyle = "rgba(230,251,255," + (0.15 + i * 0.052) + ")"
      ctx.stroke(p)
    })
    ctx.restore()
    this.move(performance.now())
  }
  move(t) {
    const g = this.flow
    g.clearRect(0, 0, this.w, this.h)
    g.lineWidth = 1.02
    g.lineCap = "round"
    g.strokeStyle = "rgba(224,250,255,.73)"
    g.beginPath()
    for (const { points: p, rate, offset } of this.paths) {
      const n = ((t * (this.drift || 1) * (0.00018 + 0.00046 * rate) + offset) % 1) * (p.length / 2 + 4)
      if (n < 1 || n >= p.length / 2 + 2) continue
      const start = Math.max(0, Math.floor(n) - 3) * 2
      g.moveTo(p[start], p[start + 1])
      for (let j = start + 2; j < p.length && j <= n * 2; j += 2) g.lineTo(p[j], p[j + 1])
    }
    g.stroke()
  }
  regionEditor(g, s) {
    const { rx, ry, band } = this.region
    this.handles = []
    if (!Number.isFinite(rx + ry) || rx <= 0 || ry <= 0) return
    const lon = band ? this.lon : s.lon,
      lat = s.lat
    const track = (x, y, mode) => {
      if (!this.picking || Math.abs(y) > 90) return
      const [px, py, z] = this.project(x, y)
      if (z < 0) return
      this.handles.push([px, py, mode])
      g.fillStyle = "#fff"
      g.strokeStyle = "#191c21"
      g.lineWidth = 1.5
      g.beginPath()
      if (mode === "center") g.arc(px, py, 7, 0, TAU)
      else g.rect(px - 5, py - 5, 10, 10)
      g.fill()
      g.stroke()
      if (mode === "center") {
        g.strokeStyle = "#fff"
        g.beginPath()
        g.arc(px, py, 13, 0, TAU)
        g.stroke()
      }
    }
    g.save()
    g.beginPath()
    g.arc(this.cx, this.cy, this.r, 0, TAU)
    g.clip()
    g.shadowColor = "#04101f"
    g.shadowBlur = 3
    for (const scale of band ? [1] : [1, 0.66, 0.33]) {
      const traces = band ? [-1, 1] : [0]
      for (const side of traces) {
        g.beginPath()
        let visible = false,
          whole = true
        for (let i = 0; i <= 360; i++) {
          const x = band ? lon + i - 180 : lon + rx * scale * Math.cos(i * D)
          const y = band ? clamp(lat + side * ry, -90, 90) : lat + ry * scale * Math.sin(i * D)
          const [px, py, z] = this.project(x, y)
          if (z < 0 || Math.abs(y) > 90) {
            visible = false
            whole = false
            continue
          }
          if (visible) g.lineTo(px, py)
          else g.moveTo(px, py)
          visible = true
        }
        if (whole && !band) {
          g.closePath()
          g.fillStyle = "#ff923015"
          g.fill()
        }
        g.lineWidth = scale === 1 ? 1.8 : 1
        g.setLineDash(scale === 1 ? [] : [4, 5])
        g.strokeStyle = scale === 1 ? "#ffe7ae" : "#ffdeb39e"
        g.stroke()
      }
    }
    g.setLineDash([])
    if (this.picking) {
      g.shadowBlur = 0
      g.fillStyle = "#ffb161"
      for (const [x, y, w] of this.region.points) {
        const [px, py, z] = this.project(x, y)
        if (z <= 0) continue
        g.globalAlpha = (0.32 + 0.68 * w) * Math.min(1, z * 5)
        g.beginPath()
        g.arc(px, py, band ? 1.45 : 1 + w * 2, 0, TAU)
        g.fill()
      }
      g.globalAlpha = 1
    }
    track(lon, lat, "center")
    for (const d of [-1, 1]) {
      if (!band) track(lon + d * rx, lat, "rx")
      track(lon, lat + d * ry, "ry")
    }
    g.restore()
    if (this.cursor && this.picking) {
      const p = this.cursor
      g.save()
      g.fillStyle = "#050f1cef"
      g.font = "13px Consolas, monospace"
      let x = clamp(p.x + 16, 0, this.w - 161),
        y = Math.max(2, p.y - 36)
      g.fillRect(x, y, 158, 26)
      g.fillStyle = "#fff"
      g.fillText(coordinate(p.lon, p.lat), x + 8, y + 17)
      g.restore()
    }
  }
  overlay() {
    const g = this.hud,
      s = this.source
    if (!g) return
    g.clearRect(0, 0, this.w, this.h)
    if (!s || (!this.tag && !this.picking)) return
    if (this.picking || this.region?.band) {
      this.regionEditor(g, s)
      return
    }
    const [x, y, z] = this.project(s.lon, s.lat)
    if (z < 0) return
    g.save()
    g.translate(x, y)
    const col = s.draft ? "#ffeab1" : "#ff933e"
    glow(g, 0, 0, 29, [
      [0, "#ff9d48ae"],
      [1, "#ff762400"],
    ])
    g.shadowBlur = 4
    g.shadowColor = "#301406"
    g.lineWidth = 1.25
    g.strokeStyle = col
    g.fillStyle = "white"
    g.beginPath()
    g.arc(0, 0, 3, 0, TAU)
    g.fill()
    g.beginPath()
    g.arc(0, 0, 10, 0, TAU)
    g.stroke()
    for (let i = 0; i < 4; i++) {
      g.rotate(PI / 2)
      g.beginPath()
      g.moveTo(7, 0)
      g.lineTo(16, 0)
      g.stroke()
    }
    const dir = x > this.cx + this.r * 0.5 || x + 204 > this.w ? -1 : 1,
      dy = y > this.h * 0.72 ? -1 : 1
    g.beginPath()
    g.moveTo(9 * dir, 9 * dy)
    g.lineTo(35 * dir, 35 * dy)
    g.lineTo(50 * dir, 35 * dy)
    g.stroke()
    g.shadowBlur = 0
    const text = (s.draft ? "草稿 · " : "") + coordinate(s.lon, s.lat)
    g.font = "12px Consolas, monospace"
    const w = g.measureText(text).width + 18,
      left = dir > 0 ? 50 : -50 - w
    g.fillStyle = "#060f19e0"
    g.fillRect(left, dy * 35 - 12, w, 24)
    g.fillStyle = col
    g.fillRect(50 * dir, dy * 35 - 12, 2, 24)
    g.fillStyle = "#fff"
    g.fillText(text, left + 10, dy * 35 + 4)
    g.restore()
  }
}
