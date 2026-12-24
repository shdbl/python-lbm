import { workspaces, isHeat, forcing, intervals, clock, estimate, choices, ampUnit } from "./views.js"
import { Globe, format, palettes, footprint } from "./globe.js"

const $ = (id) => document.getElementById(id)
const icons = {
  settings:
    "M9 4 10 2h4l1 2 2 1.2 2.5-.2 2 3.5-1.4 2v3l1.4 2-2 3.5-2.5-.2L15 20l-1 2h-4l-1-2-2-1.2-2.5.2-2-3.5 1.4-2v-3l-1.4-2 2-3.5L7 5.2Z M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
  power: "M12 2v10M7 5a9 9 0 1 0 10 0",
  arrow: "M3 12h17m-7-7 7 7-7 7",
  delete: "M3 6h18M9 6V3h6v3M5 6l1.5 15h11L19 6m-9 4v7m4-7v7",
  save: "M4 3h13l4 4v14H3V3zM8 3v6h8V3M7 21v-8h10v8",
  refresh: "M3 10a9 9 0 1 1 1 7M3 4v6h6",
  chart: "M3 4v16h18M6 15l5-6 4 3 6-8",
  sun: "M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0M12 1v3m0 16v3M1 12h3m16 0h3M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2",
  orbit: "M20.5 12A8.5 8.5 0 1 1 3.5 12A8.5 8.5 0 1 1 20.5 12M4 11C-4 19 2 21 13 15S27 3 19 6",
  archive: "M3 7h18v14H3zM2 3h20v4H2zM9 11h6",
  terminal: "M2 4h20v16H2zM6 9l3 3-3 3m6 0h5",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 5 2.3Q12 12 12 14m0 3v.2",
  expand: "M3 9V3h6M15 3h6v6M21 15v6h-6M9 21H3v-6",
  edit: "M4 16 17 3l4 4L8 20l-5 1zM14 6l4 4",
  down: "m5 9 7 7 7-7",
  right: "m9 5 7 7-7 7",
  focus:
    "M12 1v5M1 12h5M12 18v5M18 12h5M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0M14 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  pin: "M12 22C8 17 4 14 4 9a8 8 0 1 1 16 0c0 5-4 8-8 13M15 9a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  timer: "M21 13a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 8v5l3 2M9 1h6M18 6l2-2",
  minus: "M5 12h14",
  plus: "M5 12h14M12 5v14",
  sliders: "M3 5h9m4 0h5M3 12h3m4 0h11M3 19h11m4 0h3M12 3h4v4h-4zM6 10h4v4H6zM14 17h4v4h-4z",
  play: "M5 3l15 9-15 9Z",
  pause: "M6 4h4v16H6zM14 4h4v16h-4z",
  stop: "M5 5h14v14H5z",
  target: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M17 7l-3 7-7 3 3-7Z",
  corners: "M9 3v6H3M15 3v6h6M15 21v-6h6M9 21v-6H3M11 12h2",
  layers: "M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5",
  wind: "M3 8h10a3 3 0 1 0-3-3M2 12h17a3 3 0 1 0-2-5M4 16h9a3 3 0 1 1-3 3",
  grid: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M2 12h20M12 2q-10 10 0 20 10-10 0-20M4 6q8 4 16 0M4 18q8-4 16 0",
  prev: "M5 5v14M19 5 8 12l11 7Z",
  next: "M19 5v14M5 5l11 7-11 7Z",
  export: "M12 3v12m-5-5 5 5 5-5M3 15v5h18v-5",
  close: "M5 5l14 14M5 19 19 5",
}
function icon(key) {
  const fill = ["play", "pause", "prev", "next", "stop"].includes(key) ? 'fill="currentColor"' : ""
  return '<svg viewBox="0 0 24 24" aria-hidden="true"><path ' + fill + ' d="' + icons[key] + '"/></svg>'
}
document.querySelectorAll("[data-i]").forEach((i) => (i.innerHTML = icon(i.dataset.i)))
const vars = {
  speed: ["风速扰动", "m/s"],
  z: ["位势高度扰动", "m"],
  t: ["温度扰动", "K"],
  u: ["纬向风 U", "m/s"],
  v: ["经向风 V", "m/s"],
  w: ["垂直速度 ω", "hPa/s"],
  p: ["地面气压", "hPa"],
  psi: ["流函数 ψ", "m²/s"],
  chi: ["速度势 χ", "m²/s"],
}
const stateNames = {
  preparing: "准备输入",
  running: "积分中",
  writing: "后处理中",
  done: "积分完成",
  watch: "外部监视",
  error: "运行失败",
  stopped: "已停止",
  interrupted: "进程中断",
}
const pad = (n) => String(n).padStart(2, "0")
const html = (x) =>
  String(x ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
const api = async (path, params) => {
  const res = await fetch(
    "/api/" + path,
    params
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(params) }
      : {},
  )
  const data = await res.json()
  if (!res.ok) throw Error(data.error)
  return data
}
const panel = $("panel")
function modal(title, content) {
  $("modalTitle").textContent = title
  $("body").innerHTML = content
  if (!panel.open) panel.showModal()
}
$("close").onclick = () => panel.close()
panel.onclick = (e) => {
  if (e.target === panel && e.clientX < panel.getBoundingClientRect().left) panel.close()
}
let notice
function notify(msg) {
  $("toast").textContent = msg
  $("toast").hidden = false
  clearTimeout(notice)
  notice = setTimeout(() => ($("toast").hidden = true), 4000)
}
function hint(msg) {
  $("hint").textContent = msg
  $("hint").hidden = !msg
}
function bar(el) {
  el.style.setProperty("--done", (100 * (el.value - el.min)) / (el.max - el.min || 1) + "%")
}
function saveFile(name, data) {
  const url = URL.createObjectURL(new Blob([data], { type: "application/json" })),
    a = document.createElement("a")
  a.href = url
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 3000)
}

let meta,
  cfg,
  run,
  field = "z",
  day = 0,
  level = 200,
  follow = true,
  playing = false,
  rate = 1
let timer,
  lock = null,
  loaded = null,
  loading = 0,
  sequence = 0,
  submitting = false,
  activeId
let frameKey = "",
  pollTimer,
  playId = 0
let pages,
  prevLocation,
  instant = false,
  times = [],
  requestController,
  pendingFrame = false
let liveTimer,
  lastPaint = 0
let liveStamp = null
let savedTimes = [],
  windTimes = [],
  light = false,
  averageOnly = false
// Keep the cursor through an automatic fallback to a coarser time axis.
let cursorSeconds = null
const defaultPrefs = {
  display: 0,
  interval: 24,
  level: 200,
  field: "z",
  rate: 1,
  wind: true,
  grid: true,
  snap: false,
  sky: "deep",
  motion: true,
  smooth: true,
  loop: true,
  percentile: 98,
  density: 1,
  drift: 1,
  tag: true,
  tail: true,
  compact: false,
  netcdf: true,
  checks: false,
  zoom: 1,
  fps: 24,
}
let prefs = { ...defaultPrefs }
try {
  const previous = localStorage.getItem("strata.settings.v1")
  const saved = JSON.parse(localStorage.getItem("strata.settings.v2") || previous || "{}")
  if (!localStorage.getItem("strata.settings.v2") && saved.field === "speed") delete saved.field
  for (const k of Object.keys(prefs)) if (typeof saved[k] === typeof prefs[k]) prefs[k] = saved[k]
} catch {}
function applyPreferences(next, save = false) {
  const previous = prefs
  prefs = { ...next }
  if (save) {
    try {
      localStorage.setItem("strata.settings.v2", JSON.stringify(prefs))
    } catch {
      notify("此浏览器禁止本地存储，偏好仅本次生效")
    }
    if (cfg)
      for (const k of ["interval", "display", "netcdf", "checks"])
        if (next === defaultPrefs || previous[k] !== prefs[k]) cfg[k] = prefs[k]
  }
  const changed = (k) => !save || next === defaultPrefs || previous[k] !== prefs[k]
  document.body.dataset.sky = prefs.sky
  globe.still = !prefs.motion
  globe.density = prefs.density
  globe.drift = prefs.drift
  globe.tag = prefs.tag
  globe.homeZoom = prefs.zoom
  if (changed("zoom")) globe.zoom = prefs.zoom
  document.body.classList.toggle("dense", prefs.compact)
  if (changed("snap")) $("snap").checked = prefs.snap
  if (changed("wind")) $("wind").checked = prefs.wind
  if (changed("grid")) $("grid").checked = globe.grid = prefs.grid
  if (changed("rate")) rate = prefs.rate
  $("rate").textContent = rate + "×"
  if (changed("level")) level = meta.levels.includes(prefs.level) ? prefs.level : 200
  if (changed("field")) field = Object.hasOwn(vars, prefs.field) ? prefs.field : "z"
  if (changed("level") || changed("field")) lock = null
  if (changed("percentile")) lock = null
  if (cfg && (changed("smooth") || changed("level"))) cfg.replay = prefs.smooth ? prefs.level : 0
  if (cfg) {
    matchPlayback()
    fill()
  }
}
const setup = ["name", "lon", "lat", "rx", "ry", "amplitude", "days"]
const globe = new Globe((point, mode) => {
  if (!globe.picking) return
  const round = (x) => +x.toFixed(1)
  const band = cfg.forcing === "band"
  if (mode === "rx") cfg.rx = Math.max(0.1, Math.abs(round(((point.lon - cfg.lon + 540) % 360) - 180)))
  else if (mode === "ry") cfg.ry = Math.min(90, Math.max(0.1, round(Math.abs(point.lat - cfg.lat))))
  else {
    const snap = $("snap").checked
    if (!band)
      cfg.lon = snap ? ((Math.round((point.lon * 128) / 360) % 128) * 360) / 128 : round(point.lon) % 360
    cfg.lat = snap
      ? meta.lat.reduce((a, b) => (Math.abs(a - point.lat) < Math.abs(b - point.lat) ? a : b))
      : round(point.lat)
  }
  fill()
})
function pick(enabled, save = false) {
  const wasPicking = globe.picking
  if (enabled) {
    if (cfg.forcing === "none") return
    prevLocation = Object.fromEntries(["lon", "lat", "rx", "ry"].map((k) => [k, cfg[k]]))
    if (!["lon", "lat", "rx", "ry"].every((k) => $(k).disabled || $(k).reportValidity())) return
    stopPlay()
    if (innerWidth <= 960) $("viewport").scrollIntoView({ block: "center" })
  } else if (globe.picking && !save && prevLocation) Object.assign(cfg, prevLocation)
  globe.picking = enabled
  document.body.classList.toggle("editingMap", enabled)
  $("pick").setAttribute("aria-pressed", enabled)
  $("pickBar").hidden = !enabled
  $("viewport").classList.toggle("picking", enabled)
  if (cfg) {
    fill()
    renderTimeline()
  }
  if (enabled) {
    if ($("snap").checked) $("snap").onchange()
    globe.reset()
  } else if (wasPicking) globe.paint()
}
$("applyPick").onclick = () => pick(false, true)
$("discardPick").onclick = () => pick(false)
$("pick").onclick = () => pick(!globe.picking)
$("snap").onchange = () => {
  if ($("snap").checked) globe.onPick({ lon: (cfg.lon + 360) % 360, lat: cfg.lat })
}
function fill() {
  for (const k of setup) $(k).value = k === "lat" || k === "lon" ? +cfg[k].toFixed(4) : cfg[k]
  $("forcing").value = cfg.forcing
  $("interval").value = cfg.interval
  $("display").value = cfg.display
  const season = cfg.months === 3 && [3, 6, 9, 12].includes(cfg.month)
  $("season").value = season ? cfg.month : "custom"
  $("season").lastElementChild.textContent = season
    ? "自定义月份"
    : "NCEP · " + cfg.month + "月起 " + cfg.months + " 个月"
  $("dtLabel").textContent = cfg.dt + " min · " + (cfg.adaptive ? "自适应" : "固定")
  const none = cfg.forcing === "none",
    band = cfg.forcing === "band"
  $("noForcing").hidden = !none
  $("sourceControls").hidden = none
  $("centerLabel").textContent = band ? "纬向带范围" : "强迫中心与半宽"
  $("lonLabel").hidden = $("rxLabel").hidden = band
  for (const k of ["amplitude", "rx", "ry", "lon", "lat"])
    $(k).disabled = none || (band && ["lon", "rx"].includes(k))
  $("ampLabel").textContent = isHeat(cfg) ? "加热强度" : "强迫强度"
  $("ampUnit").textContent = " " + ampUnit(cfg)
  sync()
}
function sync() {
  const baseline = run?.id === "WATCH" ? meta.defaults : run?.config
  const dirty =
    baseline &&
    Object.keys(cfg).some(
      (k) =>
        (!["interval", "display", "replay", "checks", "netcdf"].includes(k) || run.active) &&
        cfg[k] !== baseline[k],
    )
  $("draft").textContent = dirty || run?.id === "WATCH" ? "下次试验" : ""
  const barEl = $("heatBar")
  barEl.min = Math.min(-20, cfg.amplitude || 0)
  barEl.max = Math.max(20, cfg.amplitude || 0)
  barEl.value = cfg.amplitude
  bar(barEl)
  $("minus").disabled = cfg.days <= 1
  $("plus").disabled = cfg.days >= 365
  $("spaceCost").textContent = estimate(cfg)
  const band = cfg.forcing === "band"
  const points = globe.picking ? footprint(cfg, meta.lat) : []
  globe.region = { rx: cfg.rx, ry: cfg.ry, band, points }
  const lon = band ? globe.lon : cfg.lon
  if (cfg.forcing === "none" || (run?.id === "WATCH" && !dirty && !globe.picking)) globe.target(NaN, NaN)
  else globe.target(lon, cfg.lat, !!dirty)
  if (globe.picking) {
    $("location").textContent =
      (band ? "全经度" : lon.toFixed(2) + "°E") +
      "  ·  " +
      cfg.lat.toFixed(2) +
      "°N  ·  " +
      points.length +
      " 个格点"
    $("pickHelp").textContent = !points.length
      ? "未覆盖格点，试试吸附网格或增大半宽"
      : "拖动" +
        (band ? "方块" : "中心或方块") +
        "调整范围  ·  半宽 " +
        (band ? "" : cfg.rx + "° × ") +
        cfg.ry +
        "°"
  }
}
for (const k of setup)
  $(k).oninput = () => {
    cfg[k] = k === "name" ? $(k).value : $(k).valueAsNumber
    sync()
  }
$("heatBar").oninput = () => {
  cfg.amplitude = +$("heatBar").value
  $("amplitude").value = cfg.amplitude
  sync()
}
for (const [key, delta] of [
  ["minus", -1],
  ["plus", 1],
])
  $(key).onclick = () => {
    cfg.days = Math.max(1, Math.min(365, (Math.round(cfg.days) || 1) + delta))
    fill()
  }
$("forcing").onchange = () => {
  const selected = $("forcing").value
  if (globe.picking) pick(false)
  cfg.forcing = selected
  fill()
}
$("display").onchange = () => {
  cfg.display = +$("display").value
  sync()
}
$("interval").onchange = () => {
  cfg.interval = +$("interval").value
  sync()
}
$("season").onchange = () => {
  if ($("season").value === "custom") {
    fill()
    pages.go("config")
    return
  }
  cfg.month = +$("season").value
  cfg.months = 3
  fill()
}
$("advanced").onclick = () => pages.go("config")

function connect(connected) {
  $("connection").classList.toggle("offline", !connected)
  $("backend").textContent = connected
    ? "本地引擎  /  " + ((run?.backend ?? (meta.native ? "cpp" : "python")) === "cpp" ? "C++" : "Python")
    : "连接中断"
}
async function fetchTimes(data, from = 0, wind = false) {
  if (!data || (wind ? data.winds : data.samples) <= from) return []
  const res = await fetch("/api/times?id=" + data.id + "&from=" + from + (wind ? "&wind=1" : ""))
  if (!res.ok) throw Error("获取时间索引失败")
  const buffer = new DataView(await res.arrayBuffer()),
    entries = []
  for (let i = 0; i + 16 <= buffer.byteLength; i += 16)
    entries.push({
      step: buffer.getUint32(i, true),
      seconds: buffer.getUint32(i + 4, true),
      peak: buffer.getFloat64(i + 8, true),
    })
  return entries
}
async function selectRun(data, ticket = sequence) {
  const [index, wind] = await Promise.all([fetchTimes(data), fetchTimes(data, 0, true)])
  if (ticket !== sequence) return
  stopPlay()
  pick(false)
  run = data
  liveStamp = null
  savedTimes = index
  windTimes = wind
  averageOnly = false
  cursorSeconds = null
  selectMode(
    data?.active ? (data.config.display !== 24 && index.length ? "sample" : "daily") : preferredMode(),
  )
  lock = null
  follow = true
  day = lastFrame()
  if (data?.active) activeId = data.id
  cfg = { ...(data && data.id !== "WATCH" ? data.config : meta.defaults) }
  if (!data?.active) {
    cfg.interval = prefs.interval
    cfg.display = prefs.display
    cfg.replay = prefs.smooth ? prefs.level : 0
    cfg.netcdf = prefs.netcdf
    cfg.checks = prefs.checks
  }
  if (data?.active && data.live?.length) liveStamp = data.live.at(-1)
  fill()
  globe.reset()
  connect(true)
  refresh()
  if (data?.active) schedulePoll(50)
}
function canShowWind() {
  return !!run && level === run.config.replay && ["u", "v", "speed", "z"].includes(field)
}
function preferredMode() {
  const ready = windTimes.length && windTimes.at(-1).seconds >= (run?.day || 0) * 86400
  return ready && canShowWind() ? "wind" : savedTimes.length ? "sample" : "daily"
}
function selectMode(mode) {
  light = mode === "wind"
  instant = mode !== "daily"
  times = light ? windTimes : savedTimes
}
function matchPlayback() {
  if (!run || (run.active && follow) || liveStamp || !day) return
  const mode = averageOnly ? "daily" : preferredMode()
  if (mode === (light ? "wind" : instant ? "sample" : "daily")) return
  cursorSeconds ??= instant ? times[day - 1]?.seconds : day * 86400
  selectMode(mode)
  day = instant
    ? nearest(cursorSeconds)
    : Math.min(lastFrame(), Math.max(1, Math.ceil(cursorSeconds / 86400)))
  if (lastFrame() < 2 && playing) stopPlay()
}
function updateAverage() {
  const btn = $("switchTime")
  btn.hidden = !!liveStamp || !run?.days?.length || preferredMode() === "daily"
  btn.setAttribute("aria-pressed", String(!instant))
  btn.title = instant ? "查看日平均场" : "返回连续回放"
}
function lastFrame() {
  return instant ? times.length : run?.day || 0
}
function timeLabel() {
  if (liveStamp) return clock(liveStamp.seconds)
  return instant && day ? clock(times[day - 1].seconds) : "DAY " + pad(day)
}
function renderTimeline() {
  const total = run?.config.days || cfg.days || 0
  const active = run?.active,
    watch = run?.id === "WATCH",
    n = lastFrame()
  const stamp = liveStamp || (instant && day ? times[day - 1] : null)
  $("stamp").textContent = timeLabel() + "   ·   " + level + " hPa"
  $("state").textContent = !run
    ? "等待启动"
    : run.id === "EXAMPLE" && run.state === "done"
      ? "示例回放"
      : stateNames[run.state]
  document.querySelector(".counter").className = "counter " + (active ? "active" : run?.state || "")
  $("day").textContent = stamp ? timeLabel() : "DAY " + pad(day)
  $("total").textContent = instant || liveStamp ? "" : " / " + pad(total)
  $("caption").textContent = run
    ? run.config.name +
      "  ·  " +
      (liveStamp
        ? (follow ? "实时" : "已暂停") +
          "  ·  已存 " +
          (run.config.interval === 24 ? run.day + " 天" : times.length + " 帧")
        : day
          ? instant
            ? day + " / " + n + " 帧"
            : "日平均"
          : "等待输出")
    : "T42L20  ·  尚无积分结果"
  updateAverage()
  const queued = liveStamp ? liveStamp.step < (run.live?.at(-1)?.step || 0) : instant && day < n
  $("follow").hidden = !(queued || (!follow && (active || watch)))
  $("follow").textContent = queued ? "跳至最新" : "跟随最新"
  const moving = playing || livePlayback()
  if ($("play").dataset.moving !== String(moving)) {
    $("play").dataset.moving = String(moving)
    $("play").firstElementChild.innerHTML = $("playDay").firstElementChild.innerHTML = icon(
      moving ? "pause" : "play",
    )
    $("play").setAttribute("aria-label", moving ? "暂停播放" : "播放回放")
  }
  const step = stamp?.step || run?.series.find((s) => s.day === day)?.steps
  $("step").textContent = step ? "STEP " + step.toLocaleString("en-US") : ""
  const scrub = $("scrub")
  const seconds = stamp?.seconds || 0
  const timed = instant || !!liveStamp
  scrub.min = timed ? 0 : 1
  scrub.max = timed ? Math.max(1, total * 86400) : Math.max(total, 1)
  scrub.value = timed ? seconds : day || 1
  bar(scrub)
  const maxLabels = innerWidth < 660 ? 6 : 10
  const labels = []
  if (timed) {
    if (total <= 2) {
      for (let i = 0; i <= 4; i++) labels.push([25 * i, i * total * 6 + "h"])
    } else {
      const stride = Math.ceil(total / (maxLabels - 1))
      for (let i = 0; i < total; i += stride)
        if (total - i >= stride * 0.6) labels.push([(100 * i) / total, "D" + i])
      labels.push([100, "D" + total])
    }
  } else {
    const interval = Math.max(1, Math.ceil((total - 1) / (maxLabels - 1)))
    for (let i = 1; i < total; i += interval)
      if (i === 1 || total - i >= interval * 0.6) labels.push([(100 * (i - 1)) / (total - 1 || 1), pad(i)])
    if (total) labels.push([total === 1 ? 0 : 100, pad(total)])
  }
  $("labels").innerHTML = labels.map(([x, d]) => '<span style="left:' + x + '%">' + d + "</span>").join("")
  $("prev").disabled = day <= (instant ? 1 : run?.days[0] || 1)
  $("next").disabled = day >= n
  scrub.disabled = (instant ? n : run?.days.length || 0) < 2
  $("play").disabled = !liveStamp && scrub.disabled
  if (liveStamp) {
    $("prev").disabled = !n
    $("next").disabled = !queued
  }
  $("backDay").disabled = $("prev").disabled
  $("forwardDay").disabled = $("next").disabled
  $("playDay").disabled = $("play").disabled
  $("export").disabled = !run || globe.picking
  const start = $("start"),
    other = activeId && activeId !== run?.id
  start.classList.toggle("stop", !!active)
  start.firstElementChild.innerHTML = icon(active ? "stop" : "power")
  start.querySelector("span").textContent = active
    ? run.owned
      ? "停止积分"
      : "积分进行中"
    : other
      ? "查看运行任务"
      : "启动积分"
  start.disabled = submitting || (active && !run.owned) || globe.picking
  chart()
}
function chart() {
  const c = $("chart"),
    g = c.getContext("2d"),
    r = liveStamp ? run.live || [] : instant ? times : run?.series || []
  const w = (c.width = 300),
    h = (c.height = 100)
  const current = liveStamp || (instant ? times[day - 1] : r.find((x) => x.day === day))
  $("peak").textContent = current ? current.peak.toFixed(2) : "—"
  c.setAttribute("aria-label", instant ? "各采样时刻全场纬向风峰值" : "各模式日末全场纬向风峰值")
  if (!r.length) return
  const max = r.reduce((m, s) => Math.max(m, s.peak), 0.01)
  const xy = (s) => [
    5 +
      (liveStamp
        ? (s.seconds - r[0].seconds) / (r.at(-1).seconds - r[0].seconds || 1)
        : instant
          ? s.seconds / 86400 / run.config.days
          : (s.day - 1) / (run.config.days - 1 || 1)) *
        (w - 11),
    h - 8 - (s.peak / max) * (h - 17),
  ]
  g.beginPath()
  const stride = Math.max(1, Math.floor(r.length / w))
  for (let i = 0; i < r.length; i += stride) g.lineTo(...xy(r[i]))
  g.lineTo(...xy(r.at(-1)))
  g.lineWidth = 3.2
  g.strokeStyle = "#ff985c"
  g.stroke()
  g.lineTo(xy(r.at(-1))[0], h)
  g.lineTo(5, h)
  g.closePath()
  const grad = g.createLinearGradient(0, 5, 0, h)
  grad.addColorStop(0, "#ff882c6b")
  grad.addColorStop(1, "#ff772300")
  g.fillStyle = grad
  g.fill()
  if (current && (!liveStamp || liveStamp.seconds >= r[0].seconds)) {
    g.fillStyle = "#ffbe70"
    g.beginPath()
    g.arc(...xy(current), 5, 0, Math.PI * 2)
    g.fill()
  }
}

function available(f) {
  if (!run) return true
  return f === "speed" ? run.fields.includes("u") && run.fields.includes("v") : run.fields.includes(f)
}
function refresh() {
  if (!available(field)) field = Object.keys(vars).find(available) || "speed"
  matchPlayback()
  const hasWind = available("speed")
  $("wind").disabled = !hasWind
  globe.wind = hasWind && $("wind").checked
  document.querySelectorAll("[data-field]").forEach((b) => {
    b.disabled = !available(b.dataset.field)
    b.setAttribute("aria-pressed", b.dataset.field === field)
  })
  $("other").innerHTML =
    '<option value="" disabled>更多变量</option>' +
    Object.entries(vars)
      .slice(3)
      .filter(([k]) => available(k))
      .map(([k, [v]]) => '<option value="' + k + '">' + v + "</option>")
      .join("")
  $("other").value = ["speed", "z", "t"].includes(field) ? "" : field
  $("other").parentElement.classList.toggle("chosen", !!$("other").value)
  $("level").value = level
  $("heightBar").value = meta.levels.indexOf(level)
  bar($("heightBar"))
  renderTimeline()
  loadFrame()
}
function renderFrame(values) {
  // Saturate the selected upper tail to keep isolated extremes from hiding the response.
  const all = values
    ? Array.from(values.subarray(16384), Math.abs)
        .filter(Number.isFinite)
        .sort((a, b) => a - b)
    : []
  const speed = field === "speed",
    scale =
      lock ||
      +(all[Math.min(all.length - 1, Math.floor((prefs.percentile / 100) * all.length))] || 1).toPrecision(
        2,
      )
  const [label, unit] = vars[field]
  $("legendTitle").textContent =
    label +
    "  ·  " +
    unit +
    (field === "p" ? "  (流线 " + level + " hPa)" : "") +
    (frameKey.includes("&wind=") ? "  ·  量化预览" : "")
  $("scaleMode").textContent = lock ? "固定色标" : "自动色标 · P" + prefs.percentile
  $("ramp").style.background =
    "linear-gradient(to right," + palettes[speed ? "speed" : "signed"].join(",") + ")"
  $("ticks").innerHTML = Array.from(
    { length: 5 },
    (_, i) => "<span>" + format(scale * (speed ? i / 4 : i / 2 - 1)) + "</span>",
  ).join("")
  globe.setFrame(values, speed, scale, unit, livePlayback() || (playing && instant))
}
// The player reads archived frames only. A live frame is an independent
// overlay while following the solver and never becomes a replay sample.
function livePlayback() {
  return !!(follow && liveStamp)
}
function nextLive() {
  if (
    !follow ||
    (!run?.active && !liveStamp) ||
    !run?.live?.length ||
    document.hidden ||
    pages?.tab !== "home"
  )
    return
  const recent = run.live
  // Bridge short stalls with existing frames before the live buffer rolls
  // over. Keep the user's display cadence and bound the catch-up delay.
  if (liveStamp && run.config.display === 0 && canShowWind() && windTimes.length) {
    const i = nearest(liveStamp.seconds, windTimes) // 1-based cursor equals the next array index
    const lag = windTimes.length - i
    if (lag > 48) return recent.at(-1)
    if (
      lag >= (liveStamp.cached == null ? 8 : 3) &&
      windTimes[i - 1].step === liveStamp.step &&
      windTimes[i].step <= recent.at(-1).step
    )
      return { ...windTimes[i], cached: i }
  }
  if (liveStamp && recent.length === 24 && recent[0].step > liveStamp.step) return recent.at(-1)
  return recent.find((s) => s.step > (liveStamp?.step || 0))
}
function queueLive() {
  clearTimeout(liveTimer)
  if (pendingFrame || !follow) return
  if (nextLive()) {
    liveTimer = setTimeout(
      () => {
        const stamp = nextLive()
        if (stamp && !pendingFrame) {
          lastPaint = performance.now()
          loadFrame(day, stamp)
        }
      },
      Math.max(0, 20 / rate - (performance.now() - lastPaint)),
    )
  } else if (!run?.active && liveStamp) {
    liveTimer = setTimeout(() => {
      if (follow && liveStamp && !run?.active) showArchive()
    }, 400)
  }
}
function showArchive() {
  cursorSeconds = null
  liveStamp = null
  averageOnly = false
  selectMode(preferredMode())
  day = lastFrame()
  refresh()
}
function followLatest() {
  cursorSeconds = null
  stopPlay()
  follow = true
  averageOnly = false
  if (run?.active && run.live?.length) {
    selectMode(savedTimes.length ? "sample" : "daily")
    day = lastFrame()
    loadFrame(day, run.live.at(-1))
  } else if (run?.active && run.config.display === 24) {
    selectMode("daily")
    liveStamp = null
    day = lastFrame()
    refresh()
  } else showArchive()
}
// While playing use a consistent stream. On a still frame prefer an original
// saved state if the experiment also recorded this exact integration step.
function frameQuery(index, stamp) {
  if (stamp?.cached != null && canShowWind()) return "&wind=" + stamp.cached
  if (stamp) return "&live=" + stamp.step
  if (!instant) return "&day=" + index
  if (!light) return "&sample=" + (index - 1)
  if (!playing && savedTimes.length) {
    const current = times[index - 1]
    const i = nearest(current.seconds, savedTimes) - 1
    if (savedTimes[i].step === current.step) return "&sample=" + i
  }
  return "&wind=" + (index - 1)
}
async function loadFrame(index = day, stamp = liveStamp) {
  const request = ++loading
  pendingFrame = false
  requestController?.abort()
  requestController = new AbortController()
  frameKey = ""
  if ((!index && !stamp) || !run) {
    loaded = null
    renderFrame(null)
    return
  }
  const url = "/api/frame?id=" + run.id + frameQuery(index, stamp) + "&level=" + level + "&field=" + field
  try {
    pendingFrame = true
    const res = await fetch(url, { signal: requestController.signal })
    if (res.status === 410 && stamp) {
      if (request !== loading) return
      if (stamp.cached == null && canShowWind() && windTimes.length) {
        const i = nearest(stamp.seconds, windTimes) - 1
        if (windTimes[i].step === stamp.step) return loadFrame(day, { ...stamp, cached: i })
      }
      if (run?.active && run.live?.length && run.live.at(-1).step > stamp.step)
        return loadFrame(day, run.live.at(-1))
      if (!run?.active || !follow) {
        notify("该实时帧已移出缓存，已返回保存的结果")
        showArchive()
      }
      return
    }
    if (!res.ok) throw Error((await res.json()).error)
    const data = new Float32Array(await res.arrayBuffer())
    if (request !== loading) return
    if (data.length !== 24576) throw Error("场数据不完整")
    if (stamp) {
      liveStamp = stamp
      renderTimeline()
    } else if (index !== day) {
      day = index
      renderTimeline()
    }
    loaded = data
    frameKey = url
    renderFrame(data)
  } catch (err) {
    if (request !== loading) return
    follow = false
    stopPlay()
    loaded = null
    renderFrame(null)
    notify(err.message)
  } finally {
    if (request === loading) {
      pendingFrame = false
      queueLive()
    }
  }
}
function changeField(key) {
  if (!key) return
  field = key
  lock = null
  refresh()
}
document.querySelectorAll("[data-field]").forEach((b) => (b.onclick = () => changeField(b.dataset.field)))
$("other").onchange = (e) => changeField(e.target.value)
$("level").onchange = (e) => {
  level = +e.target.value
  refresh()
}
$("heightBar").oninput = (e) => {
  level = meta.levels[+e.target.value]
  refresh()
}
$("wind").onchange = (e) => {
  globe.wind = e.target.checked
  globe.paint()
}
$("grid").onchange = (e) => {
  globe.grid = e.target.checked
  globe.paint()
}
$("scaleMode").onclick = () => {
  lock = lock ? null : globe.limit
  renderFrame(loaded)
}
$("zoomIn").onclick = () => globe.scale(1.18)
$("zoomOut").onclick = () => globe.scale(1 / 1.18)
$("reset").onclick = () => globe.reset()

$("focus").onclick = () => {
  document.body.classList.toggle("immersive")
  requestAnimationFrame(() => globe.resize())
}
$("full").onclick = async () => {
  try {
    if (!document.fullscreenElement) await document.documentElement.requestFullscreen()
    else await document.exitFullscreen()
  } catch {
    notify("当前窗口不支持全屏，可按 F 进入沉浸模式")
  }
}

function nearest(t, frames = times) {
  let lo = 0,
    hi = frames.length - 1
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (frames[mid].seconds < t) lo = mid + 1
    else hi = mid
  }
  return lo > 0 && t - frames[lo - 1].seconds < frames[lo].seconds - t ? lo : lo + 1
}
function seek(d, live = false) {
  if (!lastFrame()) return
  cursorSeconds = null
  liveStamp = null
  day = instant
    ? Math.max(1, Math.min(d, lastFrame()))
    : run.days.reduce((a, x) => (Math.abs(x - d) < Math.abs(a - d) ? x : a))
  follow = live
  renderTimeline()
  return loadFrame()
}
$("switchTime").onclick = () => {
  stopPlay()
  follow = false
  averageOnly = instant
  refresh()
}
function stopPlay() {
  playing = false
  playId++
  clearTimeout(timer)
  if (cfg) renderTimeline()
}
async function advance() {
  const id = playId
  const next = instant ? (day % lastFrame()) + 1 : run.days.find((x) => x > day) || run.days[0]
  const start = performance.now()
  await seek(next)
  if (!prefs.loop && day === lastFrame() && id === playId) {
    togglePlay()
    return
  }
  if (playing && playId === id)
    timer = setTimeout(
      advance,
      Math.max(0, (instant ? 1000 / prefs.fps : 620) / rate - (performance.now() - start)),
    )
}
function togglePlay() {
  if (playing) {
    stopPlay()
    if (light && savedTimes.length && frameQuery(day, null).startsWith("&sample=")) loadFrame()
    else if (instant && loaded && !pendingFrame) renderFrame(loaded)
    return
  }
  if (liveStamp && !follow) return followLatest()
  if (livePlayback()) {
    follow = false
    stopPlay()
    loadFrame()
    return
  }
  if (!run || (instant ? times.length : run.days.length) < 2) return
  playing = true
  advance()
}
$("play").onclick = togglePlay
$("playDay").onclick = togglePlay
$("forwardDay").onclick = () => $("next").click()
$("backDay").onclick = () => $("prev").click()
$("rate").onclick = () => {
  rate = rate === 2 ? 0.5 : rate * 2
  $("rate").textContent = rate + "×"
}
$("scrub").oninput = (e) => {
  stopPlay()
  seek(
    instant
      ? nearest(+e.target.value)
      : liveStamp
        ? Math.max(1, Math.round(+e.target.value / 86400))
        : +e.target.value,
  )
}
$("follow").onclick = followLatest
$("prev").onclick = () => {
  stopPlay()
  if (liveStamp) return seek(lastFrame())
  seek(instant ? day - 1 : run.days[run.days.indexOf(day) - 1] || day)
}
$("next").onclick = () => {
  stopPlay()
  if (liveStamp) return followLatest()
  seek(instant ? day + 1 : run.days[run.days.indexOf(day) + 1] || day)
}

async function openRun(id) {
  const s = ++sequence
  const data = await api("status?id=" + encodeURIComponent(id))
  if (s !== sequence) return
  panel.close()
  await selectRun(data)
}

function snapshot() {
  if (!frameKey || !run) return
  const c = document.createElement("canvas"),
    w = (c.width = 1600),
    h = (c.height = 1100)
  const g = c.getContext("2d"),
    src = $("earth")
  g.drawImage($("space"), 0, 0, w, h)
  const factor = Math.min(900 / src.height, w / src.width)
  const dw = src.width * factor,
    dh = src.height * factor
  // Omit HUD markers, which may reflect an unsubmitted draft.
  for (const id of ["earth", "flow"]) g.drawImage($(id), (w - dw) / 2, 85 + (900 - dh) / 2, dw, dh)
  g.fillStyle = "#eef5fc"
  g.font = "600 28px Segoe UI, Microsoft YaHei"
  g.fillText("python-lbm   /   " + run.config.name, 64, 68, 900)
  g.fillStyle = "#ff9c53"
  g.textAlign = "right"
  g.font = "25px Consolas"
  g.fillText("T42L20   /   " + timeLabel() + "   /   " + level + " hPa", w - 64, 68)
  const grad = g.createLinearGradient(410, 0, 1190, 0),
    colors = palettes[field === "speed" ? "speed" : "signed"]
  colors.forEach((col, i) => grad.addColorStop(i / (colors.length - 1), col))
  g.fillStyle = grad
  g.fillRect(410, 1018, 780, 8)
  g.fillStyle = "#e2efff"
  g.textAlign = "center"
  g.font = "20px Consolas"
  Array.from($("ticks").children).forEach((s, i) => g.fillText(s.textContent, 410 + i * 195, 1056))
  g.font = "21px Microsoft YaHei"
  g.fillText(
    (frameKey.includes("&wind=")
      ? "量化预览  /   "
      : instant || liveStamp
        ? "瞬时场   /   "
        : "日平均扰动   /   ") +
      $("legendTitle").textContent +
      "   /   " +
      $("scaleMode").textContent,
    800,
    998,
  )
  const a = document.createElement("a")
  a.href = c.toDataURL("image/png")
  a.download =
    "python-lbm-" +
    run.id +
    "-" +
    field +
    "-" +
    level +
    (frameKey.includes("&wind=")
      ? "-replay-step" + (liveStamp || times[day - 1]).step
      : liveStamp || instant
        ? "-step" + (liveStamp || times[day - 1]).step
        : "-day" + pad(day)) +
    ".png"
  a.click()
}
$("export").onclick = () => {
  if (!run) return
  follow = false
  stopPlay()
  if (pendingFrame) loadFrame()
  const hasConfig = run.id !== "WATCH"
  modal(
    "导出结果",
    "<p>" +
      html(run.config.name) +
      " · " +
      run.day +
      " 天</p><small>" +
      html(run.folder) +
      "</small><p>" +
      (run.nc
        ? "气压层 NetCDF 已就绪。"
        : run.active
          ? "后处理完成后可导出已启用的 NetCDF。"
          : "此记录未提供可下载的 NetCDF。") +
      '</p><div class="buttons">' +
      (frameKey ? '<button class="action" id="savePNG">球面快照 PNG</button>' : "") +
      (hasConfig ? '<button class="action" id="configOut">保存试验参数</button>' : "") +
      (run.nc
        ? '<a class="action act" download href="/api/netcdf?id=' + run.id + '">下载 NetCDF</a>'
        : "") +
      "</div>",
  )
  if (hasConfig)
    $("configOut").onclick = () => saveFile(run.id + ".json", JSON.stringify(run.config, null, 2))
  if ($("savePNG")) $("savePNG").onclick = snapshot
}
$("help").onclick = () =>
  modal(
    "控制台操作指南",
    `
  <p>左侧修改下一次试验的参数。经度东正西负，纬度北正南负，也可选择“地图选点”。右侧切换扰动场和气压层。地面气压与气压层无关，叠加的流线仍来自所选层。</p>
  <p>拖动地球旋转，滚轮缩放，悬停查看双线性插值读数。风速取当前场扰动风矢量的模，流线方向来自 U、V，动画速度仅作示意。灰暗区域可能是地形以下的缺测格点。自动色标使用设置中指定的百分位，超限饱和。点击色标右上角锁定范围。</p>
  <p>默认每步显示、每天保存日平均。回放自动匹配当前变量和气压层，点「日平均」可专看日均结果。标有“量化预览”的画面使用指定层的压缩风场和位势高度，定量分析请使用正式输出。实时缓存只保留最近 24 帧。吸附网格会将强迫中心移到最近的模式格点，关闭后可自由指定位置。D00 代表最初的 24 小时，按小时采样会显示实际跨过整点的步末时刻。拖动时间轴可查看已保存的结果，点击“跟随最新”回到实时画面。右下曲线展示各帧对应时刻或日末、全部 σ 层的最大 |U|，与所选层日平均值不同。</p>
  <p>空格 播放或暂停　·　F 沉浸模式　·　R 复位　·　Esc 退出</p>
  <small>PYTHON LBM　/　T42L20　·　NCEP/NCAR 1958–1997<br>地形 NOAA ETOPO5　·　海岸线 Natural Earth</small>`,
  )
$("start").onclick = async () => {
  if (submitting) return
  if (activeId && activeId !== run?.id) {
    await openRun(activeId)
    return
  }
  if (run?.active) {
    const key = run.id
    modal(
      "停止本次积分？",
      "<p>停止后会保留已完成的逐日文件。当前写入可能中断，无法保证生成最终 NetCDF。</p><div class='buttons'><button class='action' id='continue'>继续积分</button><button class='action act' id='confirm'>停止积分</button></div>",
    )
    $("continue").onclick = () => panel.close()
    $("confirm").onclick = async () => {
      $("confirm").disabled = true
      try {
        const ticket = ++sequence
        const stopped = await api("stop?id=" + key, {})
        activeId = null
        panel.close()
        if (ticket === sequence) {
          const [index, wind] = await Promise.all([fetchTimes(stopped), fetchTimes(stopped, 0, true)])
          if (ticket !== sequence) return
          savedTimes = index
          windTimes = wind
          times = light ? windTimes : savedTimes
          run = stopped
          if (follow) showArchive()
          else refresh()
        }
      } catch (e) {
        panel.close()
        notify(e.message)
      }
    }
    return
  }
  if (!setup.every((k) => $(k).reportValidity())) return
  if (cfg.forcing !== "none" && !footprint(cfg, meta.lat).length)
    notify("当前范围未覆盖有效格点，本次水平强迫为零")
  if (cfg.forcing !== "none" && cfg.end > cfg.days) {
    notify("请在全部参数中将强迫截止日调至积分天数以内")
    return
  }
  try {
    submitting = true
    ++sequence
    $("start").disabled = true
    const data = await api("start", cfg.forcing === "none" ? { ...cfg, end: 0 } : cfg)
    await selectRun(data)
  } catch (e) {
    notify(e.message)
  } finally {
    submitting = false
    renderTimeline()
  }
}
function schedulePoll(delay) {
  clearTimeout(pollTimer)
  pollTimer = setTimeout(poll, delay)
}
async function poll() {
  try {
    if (!meta || submitting) return
    const s = sequence,
      id = run?.id
    if (id && (run.active || id === "WATCH" || $("connection").classList.contains("offline"))) {
      const next = await api("status?id=" + id)
      if (s !== sequence || id !== run?.id) return
      const [extra, wextra] = await Promise.all([
        fetchTimes(next, savedTimes.length),
        fetchTimes(next, windTimes.length, true),
      ])
      if (s !== sequence || id !== run?.id) return
      for (const entry of extra) savedTimes.push(entry)
      for (const entry of wextra) windTimes.push(entry)
      const changed =
        run.day !== next.day ||
        run.state !== next.state ||
        run.config.days !== next.config.days ||
        run.config.name !== next.config.name
      const previous = day
      run = next
      connect(true)
      if (!run.active && activeId === id) activeId = null
      const hasStream = !!(run.active && (run.live?.length || run.streaming))
      if (follow) {
        cursorSeconds = null
        if (!run.active && !liveStamp && !hasStream) selectMode(preferredMode())
        day = lastFrame()
      }
      if (pages?.tab === "home" && !document.hidden) {
        if (
          (!liveStamp && (!hasStream || !follow) && (day !== previous || changed)) ||
          (changed && !available(field)) ||
          (!frameKey && day && !playing && !pendingFrame && !liveStamp && !hasStream)
        )
          refresh()
        else if (extra.length || changed) renderTimeline()
        queueLive()
        if (run.error && changed) notify("运行失败，请查看运行日志")
      }
    } else {
      const list = await api("runs")
      if (s !== sequence) return
      activeId = list.find((r) => r.active)?.id
      connect(true)
      if (run && !list.some((x) => x.id === run.id)) {
        if (list.length) await openRun(list[0].id)
        else await selectRun(null)
      } else if (!run && list.length) await openRun(list[0].id)
      else if (pages?.tab === "home") renderTimeline()
    }
  } catch {
    connect(false)
  } finally {
    schedulePoll(
      run?.active && run.config.display !== 24 && !document.hidden && pages?.tab === "home"
        ? 55
        : run?.active || run?.id === "WATCH"
          ? 500
          : 4200,
    )
  }
}
window.addEventListener("resize", () => {
  if (pages?.tab === "home") renderTimeline()
})
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && pages?.tab === "home") {
    if (follow && run?.active && run.live?.length) followLatest()
    else if (follow && liveStamp && !run?.active) showArchive()
    else refresh()
  }
})
document.addEventListener("keydown", (e) => {
  if (pages?.tab !== "home") return
  if (e.code === "Escape" && globe.picking) {
    pick(false)
    return
  }
  if (panel.open || e.target.matches("input,select,textarea") || e.ctrlKey || e.metaKey || e.altKey) return
  if (e.code === "Space" && !e.target.closest("button")) {
    e.preventDefault()
    togglePlay()
  }
  if (e.code === "KeyF") $("focus").click()
  if (e.code === "KeyR") globe.reset()
  if (e.code === "Escape") {
    if (globe.picking) pick(false)
    else if (document.body.classList.contains("immersive")) $("focus").click()
  }
})
// Small layer glyphs. These are stylized keys, independent of the data viewport.
document.querySelectorAll(".layers canvas").forEach((c, i) => {
  const w = (c.width = 150),
    h = (c.height = 100),
    g = c.getContext("2d")
  const colors = [
    ["#0c3558", "#1597ab", "#69ecd8", "#225785"],
    ["#13224a", "#5854a8", "#a5a2ef", "#303a83"],
    ["#392648", "#ef6244", "#ffc277", "#c84632"],
  ][i]
  const grad = g.createLinearGradient(20, 0, 80, h)
  colors.forEach((col, k) => grad.addColorStop(k / 3, col))
  g.fillStyle = grad
  g.fillRect(0, 0, w, h)
  for (let n = -10; n < 30; n++) {
    g.beginPath()
    for (let x = 0; x <= w; x += 2) {
      let y =
        n * (i === 1 ? 9 : 4) -
        x * 0.14 +
        11 * Math.sin(x * 0.048 + n * 0.28) +
        9 * Math.cos(n * 0.25 + x * 0.026)
      g.lineTo(x, y)
    }
    g.lineWidth = i === 2 ? 9 : 1.6
    g.strokeStyle = n % 3 === 0 ? "#14183342" : "#ffffff85"
    if (i === 0) g.setLineDash([Math.abs(n + 12), 3 + (n % 4)])
    if (i === 2) g.strokeStyle = n % 3 === 0 ? "#ff5c1a2d" : "#33002024"
    g.stroke()
  }
})
async function init() {
  $("start").disabled = true
  try {
    meta = await api("init")
    applyPreferences(prefs)
    connect(true)
    setup
      .filter((k) => meta.limits[k])
      .forEach((k) => {
        ;[$(k).min, $(k).max] = meta.limits[k]
      })
    $("forcing").innerHTML = choices(forcing, meta.defaults.forcing)
    $("interval").innerHTML = choices(intervals, prefs.interval)
    $("display").innerHTML = choices(intervals, prefs.display)
    $("level").innerHTML = meta.levels
      .map((l) => '<option value="' + l + '">' + l + " hPa</option>")
      .join("")
    activeId = meta.runs.find((r) => r.active)?.id
    const initial =
      meta.runs.find((r) => r.id === "WATCH") ||
      meta.runs.find((r) => r.active) ||
      meta.runs.find((r) => r.day) ||
      meta.runs[0]
    await Promise.all([globe.load(meta.lat), initial ? openRun(initial.id) : selectRun(null)])
    hint("")
    pages = workspaces({
      api,
      html,
      stateNames,
      meta,
      current: () => run,
      draft: () => cfg,
      setDraft: (c) => {
        cfg = c
        fill()
      },
      openRun,
      icon,
      vars,
      land: globe.land,
      preferences: () => prefs,
      defaultPrefs,
      applyPreferences,
      modal,
      changeStorage: async (root) => {
        const updated = await api("storage", { root })
        ++sequence
        const draft = { ...cfg }
        const list = await api("runs")
        activeId = list.find((r) => r.active)?.id
        if (list.length) await openRun(activeId || list[0].id)
        else await selectRun(null)
        cfg = draft
        fill()
        return updated
      },
      afterDelete: async (id, list) => {
        if (id !== run?.id) return
        ++sequence
        if (list.length) await openRun(list.find((r) => r.active)?.id || list[0].id)
        else await selectRun(null)
      },
      notify,
      stopPlay,
      pick,
      cancelPick: () => {
        if (globe.picking) pick(false)
      },
      observe: () => {
        globe.resize()
        refresh()
      },
    })
    schedulePoll(100)
  } catch (e) {
    connect(false)
    hint("载入失败 · " + e.message + "，正在重试")
    setTimeout(init, 4000)
  }
}
init()
