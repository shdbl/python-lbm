// Locator maps use the same offline elevation and land mask as the globe.
// as the globe. They are context for navigation, separate from simulated data.
const TAU = 2 * Math.PI
function address(lon, lat) {
  const row = Math.max(0, Math.min(1535, Math.floor(((90 - lat) * 1536) / 180)))
  const col = Math.floor((((lon + 540) % 360) * 3072) / 360)
  return row * 3072 + col
}
export function locator(canvas, land, c) {
  if (!canvas || !c) return
  const g = canvas.getContext("2d")
  const w = (canvas.width = 760),
    h = (canvas.height = 205)
  const lon = c.lon ?? 145,
    lat = c.lat ?? 15,
    unit = Math.max(2.12, Math.min(4.1, 68 / (c.ry || 15), 310 / (c.rx || 30)))
  const img = g.createImageData(w, h)
  const { data } = img
  for (let i = 0; i < w; i++) {
    const x = (i - w / 2) / unit
    for (let j = 0; j < h; j++) {
      const y = (h / 2 - j) / unit,
        k = 4 * (j * w + i)
      if (Math.abs(lat + y) > 90) continue
      const n = address(lon + x, lat + y),
        z = land[n],
        dry = z >> 7
      const coast = ((z ^ land[n + 1]) | (z ^ land[n + 3072])) >> 7
      const v =
        (dry ? 30 : 3) + 0.48 * ((z & 127) - 48) + coast * 68 + ((z & 127) - (land[n - 3073] & 127)) * 1.4
      const dist = Math.hypot(c.forcing === "band" ? 0 : x / c.rx, y / c.ry)
      const heat =
        c.forcing && c.forcing !== "none" && dist <= 1
          ? c.forcing === "band"
            ? 0.46
            : Math.sqrt(1 - dist)
          : 0
      data[k] = 9 + 0.72 * v + 200 * heat
      data[k + 1] = 26 + v + 77 * heat
      data[k + 2] = 43 + 1.32 * v + 11 * heat
      data[k + 3] = 255
    }
  }
  g.putImageData(img, 0, 0)
  g.strokeStyle = "#bedbf82e"
  for (let i = -6; i <= 6; i++) {
    const v = i * 15 * unit
    g.beginPath()
    g.moveTo(w / 2 + v, 0)
    g.lineTo(w / 2 + v, h)
    g.moveTo(0, h / 2 + v)
    g.lineTo(w, h / 2 + v)
    g.stroke()
  }
  if (!c.forcing || c.forcing === "none") return
  g.translate(w / 2, h / 2)
  g.strokeStyle = "#ffb76e"
  g.lineWidth = 1.7
  g.beginPath()
  if (c.forcing === "band") {
    for (const side of [-1, 1]) {
      g.moveTo(-w / 2, side * c.ry * unit)
      g.lineTo(w / 2, side * c.ry * unit)
    }
  } else g.ellipse(0, 0, Math.max(0, c.rx * unit), Math.max(0, c.ry * unit), 0, 0, TAU)
  g.stroke()
  g.strokeStyle = "#ffefd2"
  g.beginPath()
  g.arc(0, 0, 13, 0, TAU)
  g.stroke()
  g.fillStyle = "white"
  g.beginPath()
  g.arc(0, 0, 5, 0, TAU)
  g.fill()
}
export function trend(canvas, series) {
  const ctx = canvas.getContext("2d")
  const w = (canvas.width = 680),
    h = (canvas.height = 166)
  const high = Math.max(0.01, ...series.map((r) => r.peak))
  ctx.strokeStyle = "#8eacc532"
  for (let i = 0; i < 4; i++) {
    ctx.beginPath()
    ctx.moveTo(0, 10 + i * 47)
    ctx.lineTo(w, 10 + i * 47)
    ctx.stroke()
  }
  ctx.strokeStyle = "#ffaf70"
  ctx.lineWidth = 3
  ctx.lineJoin = "round"
  ctx.beginPath()
  for (const [i, s] of series.entries()) {
    const x = 5 + ((w - 10) * i) / (series.length - 1 || 1),
      y = h - 15 - ((h - 30) * s.peak) / high
    ctx.lineTo(x, y)
    if (i === series.length - 1) {
      ctx.stroke()
      ctx.lineTo(x, h)
      ctx.lineTo(5, h)
      ctx.closePath()
      const grad = ctx.createLinearGradient(0, 0, 0, h)
      grad.addColorStop(0, "#ff914c77")
      grad.addColorStop(1, "#ff873000")
      ctx.fillStyle = grad
      ctx.fill()
      ctx.beginPath()
      ctx.arc(x, y, 5, 0, TAU)
      ctx.fillStyle = "#ffdcbc"
      ctx.fill()
    }
  }
}
