import { locator, trend } from "./scenery.js"
// Full-page workspaces share the current draft and run with the globe.
const $ = (id) => document.getElementById(id)
export const forcing = {
  heat: "局地加热 / 冷却",
  band: "纬向带状加热",
  vorticity: "涡度强迫",
  divergence: "散度强迫",
  none: "无强迫对照",
}
export const intervals = {
  0: "每个积分步",
  1: "每 1 小时",
  3: "每 3 小时",
  6: "每 6 小时",
  24: "每天（日平均）",
}
export const profiles = { 2: "高斯型", 1: "正弦型", 3: "均匀型" }
export const isHeat = (c) => ["heat", "band"].includes(c.forcing)
export const ampUnit = (c) => (isHeat(c) ? "K/day" : "10⁻⁵ s⁻¹/day")
export const estimate = (c) => {
  const n = c.interval === 24 ? 0 : c.days * (c.interval ? 24 / c.interval : 1440 / c.dt)
  const cache = c.replay && c.interval !== 0 ? c.days * (1440 / c.dt) * (49180 / 1048576) : 0
  const mb = 80 + c.days * 20 + n * 2.53125 + cache
  return isFinite(mb)
    ? "约 " + (mb > 1024 ? (mb / 1024).toFixed(1) + " GiB" : Math.round(mb) + " MiB")
    : "—"
}
export const choices = (values, v) =>
  Object.entries(values)
    .map(
      ([k, label]) => '<option value="' + k + '" ' + (k == v ? "selected" : "") + ">" + label + "</option>",
    )
    .join("")
const date = (t) => (t ? new Date(t * 1000).toLocaleString("zh-CN", { hour12: false }) : "—")
const months = (c) =>
  c.month
    ? c.months === 12
      ? "全年"
      : Array.from({ length: c.months }, (_, i) => ((c.month + i - 1) % 12) + 1).join("、") + " 月"
    : "外部基本态"
const pad = (n) => String(n).padStart(2, "0")
export const clock = (seconds) => {
  const s = Math.floor(seconds)
  return (
    "D" +
    pad(Math.floor(s / 86400)) +
    " " +
    pad(Math.floor(s / 3600) % 24) +
    ":" +
    pad(Math.floor(s / 60) % 60) +
    (s % 60 ? ":" + pad(s % 60) : "")
  )
}
const fieldSpecs = [
  ["基本态", ["name", "month", "months", "zonal"]],
  [
    "强迫设置",
    ["forcing", "amplitude", "lon", "lat", "rx", "ry", "profile", "sigma", "width", "scale", "end"],
  ],
  ["积分与计算", ["days", "dt", "adaptive", "diffusion", "backend", "threads"]],
  ["监视与输出", ["display", "interval", "netcdf", "checks"]],
]
const labels = {
  name: "试验名称",
  month: "基本态起始月",
  months: "连续平均月数",
  zonal: "纬向平均基本态",
  forcing: "强迫类型",
  amplitude: "强迫强度",
  lon: "中心经度 (°E)",
  lat: "中心纬度 (°N)",
  rx: "经度半宽 (°)",
  ry: "纬度半宽 (°)",
  profile: "垂直廓线",
  sigma: "峰值 σ",
  width: "垂直宽度系数",
  scale: "强迫倍率",
  end: "截止日 · 0 表示持续",
  days: "积分天数",
  dt: "常规步长 (分钟)",
  adaptive: "自适应调步",
  diffusion: "扩散衰减 (天)",
  backend: "计算后端",
  threads: "线程数 · 0 表示自动",
  display: "画面更新",
  interval: "结果保存",
  netcdf: "导出 NetCDF",
  checks: "执行范围检查",
}
const backendNames = { auto: "自动", cpp: "C++", python: "Python" }
const dtOptions = Object.fromEntries(
  [1, 2, 3, 4, 5, 6, 8, 9, 10, 12, 15, 16, 18, 20, 24, 30, 32, 36, 40, 45, 48, 60].map((x) => [x, x]),
)
const lists = {
  display: intervals,
  forcing,
  profile: profiles,
  interval: intervals,
  backend: backendNames,
  dt: dtOptions,
}
function applicable(k, c) {
  if (c.forcing === "none" && k !== "forcing" && fieldSpecs[1][1].includes(k)) return false
  if (c.forcing === "band" && ["lon", "rx"].includes(k)) return false
  if (c.profile !== 2 && ["sigma", "width"].includes(k)) return false
  if (k === "threads" && c.backend === "python") return false
  return true
}
export function workspaces({
  api,
  html,
  stateNames,
  meta,
  current,
  draft,
  setDraft,
  openRun,
  icon,
  land,
  preferences,
  defaultPrefs,
  applyPreferences,
  vars,
  modal,
  afterDelete,
  changeStorage,
  cancelPick,
  notify,
  observe,
  pick,
  stopPlay,
}) {
  const root = $("workspace")
  const glyph = (k) => '<i data-i="' + k + '">' + icon(k) + "</i>"
  const size = (bytes) =>
    bytes == null ? "—" : bytes < 1024 ? bytes + " B" : bytes < 2 ** 20 ? (bytes / 1024).toFixed(1) + " KiB" : bytes >= 2 ** 30 ? (bytes / 2 ** 30).toFixed(1) + " GiB" : (bytes / 2 ** 20).toFixed(1) + " MiB"
  const mapStrip = '<canvas class="locator" aria-label="强迫范围示意图"></canvas>'
  let tab = "home",
    revision = 0,
    timer,
    logId,
    selected,
    editing,
    origin
  const metric = (title, value) =>
    "<div><small>" + title + "</small><strong>" + html(value) + "</strong></div>"
  const line = (name, value) =>
    '<div class="kv"><span>' + html(name) + "</span><b>" + html(value) + "</b></div>"
  const header = (title, sub, actions = "") =>
    '<div class="pageTitle"><div class="pageName"><h1>' +
    title +
    "</h1><p>" +
    html(sub) +
    '</p></div><div class="pageActions">' +
    actions +
    "</div></div>"
  const message = (err) => {
    if (tab !== "home") notify(err.message)
  }
  const route = () =>
    ["config", "archive", "logs", "settings"].includes(location.hash.slice(1))
      ? location.hash.slice(1)
      : "home"
  function go(next) {
    if (next === route()) show()
    else location.hash = next
  }
  function show() {
    clearTimeout(timer)
    revision++
    stopPlay()
    const next = route()
    if (tab === "home" && next !== "home") cancelPick()
    if (tab === "config" && editing && $("params")?.checkValidity()) setDraft({ ...editing })
    tab = next
    document.querySelectorAll("nav button").forEach((b) => {
      b.classList.toggle("current", b.id === tab)
      if (b.id === tab) b.setAttribute("aria-current", "page")
      else b.removeAttribute("aria-current")
    })
    document.body.classList.toggle("pageOpen", tab !== "home")
    document.body.dataset.page = tab
    root.hidden = tab === "home"
    root.innerHTML = ""
    document.body.classList.remove("immersive")
    window.scrollTo(0, 0)
    if (tab === "home") {
      observe()
      return
    }
    if (tab === "config") {
      editing = { ...draft() }
      origin = { ...editing }
      configPage()
      return
    }
    if (tab === "archive") {
      selected = current()?.id
      archivePage().catch(message)
    }
    if (tab === "logs") logPage().catch(message)
    if (tab === "settings") settingsPage()
  }
  function field(k) {
    const v = editing[k],
      range = meta.limits[k]
    const limit = range
      ? ' min="' +
        range[0] +
        '" max="' +
        range[1] +
        '" step="' +
        (["days", "threads", "month", "months"].includes(k) ? 1 : "any") +
        '"'
      : ""
    let input
    if (lists[k]) input = '<select name="' + k + '">' + choices(lists[k], v) + "</select>"
    else if (typeof v === "boolean")
      input = '<input name="' + k + '" type="checkbox" ' + (v ? "checked" : "") + ">"
    else
      input =
        '<input name="' +
        k +
        '" type="' +
        (k === "name" ? "text" : "number") +
        '" ' +
        limit +
        ' value="' +
        html(v) +
        '" required ' +
        (k === "name" ? ' maxlength="36" pattern=".*\\S.*"' : "") +
        ">"
    return '<label class="setting" id="row-' + k + '"><span>' + labels[k] + "</span>" + input + "</label>"
  }
  function configPage(section = 0) {
    root.innerHTML =
      header(
        "试验配置",
        "修改仅用于下一次积分",
        '<button class="action" id="undoDraft">' +
          glyph("refresh") +
          '撤销修改</button><button class="action act" form="params">应用并返回模拟' +
          glyph("arrow") +
          "</button>",
      ) +
      '<div class="configGrid"><form id="params" class="sheet"><div class="sectionTabs">' +
      fieldSpecs
        .map(
          ([t], i) =>
            '<button type="button" data-section="' +
            i +
            '">' +
            glyph(["grid", "target", "timer", "save"][i]) +
            t +
            "</button>",
        )
        .join("") +
      "</div>" +
      fieldSpecs
        .map(
          ([title, keys], i) =>
            '<section class="configSection"><h2><span>0' +
            (i + 1) +
            "</span>" +
            title +
            (i === 1 ? '<button id="mapEdit" type="button">在地图上编辑范围 ↗</button>' : "") +
            '</h2><div class="settings">' +
            keys.map(field).join("") +
            "</div>" +
            [
              '<div class="monthBand" aria-label="基本态月份"></div>',
              '<button type="button" id="mapStrip" title="在球面编辑强迫范围">' +
                mapStrip +
                "<span>编辑范围 ↗</span></button>",
              "<p>自适应调步会根据运行状态调整步长。线程数为 0 时由后端自动分配。</p>",
              '<p id="cadenceNote"></p>',
            ][i] +
            "</section>",
        )
        .join("") +
      '<div class="buttons"><button id="defaults" type="button">恢复默认配置</button><button class="action" type="button" id="nextSection"></button></div></form><aside class="sheet summary" id="summary"></aside></div>'
    const form = $("params")
    const pieces = [...form.querySelectorAll(".configSection")]
    function choose(i) {
      section = i
      pieces.forEach((s, j) => (s.hidden = i !== j))
      form.querySelectorAll("[data-section]").forEach((b, j) => {
        b.setAttribute("aria-pressed", j === i)
        b.onclick = () => choose(j)
      })
      $("nextSection").innerHTML = (i < 3 ? fieldSpecs[i + 1][0] : "应用并返回模拟") + glyph("arrow")
      $("nextSection").onclick = () => (i < 3 ? choose(i + 1) : form.requestSubmit())
    }
    form.addEventListener(
      "invalid",
      () => choose(pieces.findIndex((s) => s.querySelector(":invalid"))),
      true,
    )
    choose(section)
    if (!meta.native) form.elements.namedItem("backend").querySelector('[value="cpp"]').disabled = true
    function review() {
      const c = editing
      for (const [k] of Object.entries(labels)) {
        const hidden = !applicable(k, c)
        $("row-" + k).hidden = hidden
        form.elements.namedItem(k).disabled = hidden
      }
      $("row-amplitude").firstChild.textContent = "强迫强度 (" + ampUnit(c) + ")"
      $("mapEdit").hidden = $("mapStrip").hidden = c.forcing === "none"
      locator($("mapStrip").querySelector("canvas"), land, c)
      form.querySelector(".monthBand").innerHTML =
        "<span>NCEP  /  月份</span>" +
        Array.from(
          { length: 12 },
          (_, i) =>
            '<b class="' + ((i - c.month + 13) % 12 < c.months ? "on" : "") + '">' + (i + 1) + "</b>",
        ).join("")
      $("cadenceNote").textContent =
        "画面" +
        intervals[c.display] +
        "更新。" +
        (c.interval === 24
          ? "正式结果每天保存一次。"
          : "日平均照常保存，另存" + intervals[c.interval] + "的瞬时场。") +
        (c.replay && c.interval !== 0 ? "另有 " + c.replay + " hPa 的回放缓存，已计入磁盘预估。" : "")
      form.elements.namedItem("end").max = c.days || 365
      const curve = Array.from({ length: 101 }, (_, i) => {
        const s = i / 100,
          v =
            c.profile === 3
              ? 1
              : c.profile === 1
                ? Math.sin(s * Math.PI)
                : Math.exp(-c.width * (s - c.sigma) ** 2)
        return (24 + v * 184).toFixed(2) + "," + (10 + s * 96)
      }).join(" ")
      $("summary").innerHTML =
        "<h2>" +
        glyph("layers") +
        "试验摘要</h2><h3>" +
        html(c.name) +
        "</h3>" +
        line("NCEP", months(c)) +
        line("模式", "T42L20") +
        line("强迫", forcing[c.forcing]) +
        (c.forcing !== "none"
          ? line("施加强度", Number((c.scale * c.amplitude).toPrecision(4)) + " " + ampUnit(c)) +
            '<div class="profile"><span>' +
            profiles[c.profile] +
            '垂直廓线 · 相对幅度</span><svg viewBox="0 0 238 117"><path d="M24 10V106H212M24 58H212M24 10H212" stroke="#435364" fill="none"/><polygon points="24,10 ' +
            curve +
            ' 24,106" fill="#ff8d3920"/><polyline points="' +
            curve +
            '" fill="none" stroke="#ff9a54" stroke-width="2"/><text x="2" y="14">0</text><text x="2" y="110">1</text><text x="2" y="61">σ</text></svg></div>'
          : "") +
        line("积分", c.days + " 天 · " + c.dt + " min") +
        line("画面更新", intervals[c.display]) +
        line("结果保存", intervals[c.interval]) +
        line("预计磁盘占用", estimate(c))
    }
    form.oninput = (e) => {
      const el = e.target,
        k = el.name
      if (!k) return
      editing[k] =
        el.type === "checkbox"
          ? el.checked
          : typeof meta.defaults[k] === "number"
            ? Number(el.value)
            : el.value
      review()
    }
    const apply = () => {
      if (!form.reportValidity()) return false
      setDraft({ ...editing })
      go("home")
      return true
    }
    form.onsubmit = (e) => {
      e.preventDefault()
      apply()
    }
    $("mapEdit").onclick = () => {
      if (apply()) window.addEventListener("hashchange", () => pick(true), { once: true })
    }
    $("mapStrip").onclick = () => $("mapEdit").click()
    $("undoDraft").onclick = () => {
      editing = { ...origin }
      configPage(section)
    }
    $("defaults").onclick = () => {
      editing = {
        ...meta.defaults,
        display: preferences().display,
        interval: preferences().interval,
        replay: preferences().smooth ? preferences().level : 0,
        netcdf: preferences().netcdf,
        checks: preferences().checks,
      }
      configPage(section)
    }
    review()
  }
  const sampled = (r) => (r.id === "WATCH" || r.config.interval === 24 ? "日平均" : r.samples + " 帧")
  function breakdown(r) {
    if(!r.parts) return ""
    const names={model:"模式输出",netcdf:"NetCDF",replay:"回放与瞬时场",other:"检查点与其他"}
    const parts=Object.entries(r.parts).filter(([,n])=>n>0)
    return '<details open class="usage"><summary>存储构成 <b>'+size(r.size)+'</b></summary><div class="usageBar">'+
      parts.map(([k,n])=>'<i class="'+k+'" style="flex:'+n+'"></i>').join("")+'</div>'+
      parts.map(([k,n])=>'<div class="kv"><span><i class="'+k+'"></i>'+names[k]+'</span><b>'+size(n)+'</b></div>').join("")+'</details>'
  }
  function summary(r) {
    const c = r.config
    return (
      "<h2>记录详情" +
      (r.id !== "WATCH"
        ? '<button type="button" id="deleteRun" ' +
          (r.active ? "disabled" : "") +
          ">" +
          glyph("delete") +
          "删除</button>"
        : "") +
      "</h2>" +
      (r.id !== "WATCH" ? mapStrip : "") +
      "<h3>" +
      html(c.name) +
      "</h3><p>" +
      html(r.id) +
      "</p>" +
      '<div class="buttons"><button class="action act" id="replay">查看试验</button><button class="action" id="inspectLogs">查看日志</button>' +
      (r.id === "WATCH" ? "" : '<button class="action" id="reuse">复用参数</button>') +
      (r.nc ? '<a class="action" href="/api/netcdf?id=' + r.id + '" download>NetCDF ↓</a>' : "") +
      "</div>" +
      breakdown(r) + line("状态", stateNames[r.state]) +
      line("开始", date(r.started)) +
      line("结束", date(r.finished)) +
      line("运行环境", (backendNames[r.backend] || "—") + (r.threads ? " · " + r.threads + " 线程" : "")) +
      line("已完成", r.day + " / " + c.days + " 天") +
      line("结果保存", intervals[c.interval]) +
      (r.winds ? line("回放缓存", c.replay + " hPa · " + r.winds + " 帧") : "") +
      (r.id === "WATCH"
        ? ""
        : "<details open><summary>基本态与强迫</summary>" +
          line("NCEP", months(c)) +
          line("强迫类型", forcing[c.forcing]) +
          (c.forcing === "none"
            ? ""
            : line("中心", c.forcing === "band" ? c.lat + "°N" : c.lon + "°E · " + c.lat + "°N") +
              line("半宽", c.forcing === "band" ? c.ry + "°" : c.rx + "° × " + c.ry + "°") +
              line("幅度", c.amplitude + " " + ampUnit(c)) +
              line("垂直廓线", profiles[c.profile])) +
          "</details><details><summary>全部参数</summary>" +
          Object.keys(labels)
            .filter((k) => applicable(k, c))
            .map((k) =>
              line(
                labels[k],
                lists[k]?.[c[k]] ?? (typeof c[k] === "boolean" ? (c[k] ? "是" : "否") : c[k]),
              ),
            )
            .join("") +
          "</details>")
    )
  }

  async function archivePage() {
    const rev = revision
    root.innerHTML =
      header(
        "试验档案",
        "正在统计文件大小…",
        '<button class="action" id="reload">' + glyph("refresh") + "刷新列表</button>",
      ) +
      '<div class="archiveGrid"><section class="sheet"><div class="filters"><input type="search" id="findRun" placeholder="搜索名称或记录编号" aria-label="搜索试验"><select id="byStatus" aria-label="筛选状态"><option value="">全部状态</option><option value="active">运行中</option><option value="done">已完成</option><option value="unfinished">未完成</option></select></div><div id="records"></div></section><aside class="summary sheet" id="detail"></aside></div>'
    let descending = null
    let list = []
    const render = () => {
      const q = $("findRun").value.toLowerCase(),
        f = $("byStatus").value
      const filtered = list.filter(
        (r) =>
          (r.config.name + " " + r.id).toLowerCase().includes(q) &&
          (!f ||
            (f === "active"
              ? r.active
              : f === "done"
                ? r.state === "done"
                : !r.active && r.state !== "done")),
      )
      const measured=list.filter(r=>r.size!=null)
      root.querySelector(".pageName p").textContent = list.length+" 项试验　·　"+(measured.length===list.length?"总占用 ":"已统计 ")+size(measured.reduce((n,r)=>n+r.size,0))
      if(descending!==null) filtered.sort((a,b)=>a.size==null?Number(b.size!=null):b.size==null?-1:descending?b.size-a.size:a.size-b.size)
      if (!filtered.some((r) => r.id === selected)) selected = filtered[0]?.id
      $("records").innerHTML = filtered.length
        ? '<div class="recordGrid heading"><span>试验 / 时间</span><span>强迫</span><span>进度</span><button id="sortSize" title="按文件大小排序，再次点击切换顺序">大小 '+(descending===null?"↕":descending?"↓":"↑")+'</button><span>状态</span></div>' +
          filtered
            .map(
              (r) =>
                '<button class="recordGrid record ' +
                (selected === r.id ? "selected" : "") +
                '" data-id="' +
                html(r.id) +
                '"><span class="recordName"><b>' +
                html(r.config.name) +
                "</b><small>" +
                date(r.started) +
                "</small></span><span>" +
                html(forcing[r.config.forcing] || "外部试验") +
                "</span><span>" +
                r.day +
                " / " +
                r.config.days +
                " 天<small>" +
                sampled(r) +
                '</small></span><span class="bytes">'+size(r.size)+'</span><span class="' +
                r.state +
                '">' +
                stateNames[r.state] +
                "</span></button>",
            )
            .join("")
        : '<p class="empty">没有匹配的试验</p>'
      const r = filtered.find((r) => r.id === selected)
      if (!r) {
        $("detail").innerHTML = "请选择一条记录"
        return
      }
      const expanded = [...$("detail").querySelectorAll("details")].map((d) => d.open)
      $("detail").innerHTML = summary(r)
      locator($("detail").querySelector("canvas"), land, r.config)
      if ($("deleteRun")) $("deleteRun").onclick = () => confirmDelete(r).catch(message)
      $("detail")
        .querySelectorAll("details")
        .forEach((d, i) => (d.open = expanded[i] ?? d.open))
      $("replay").onclick = async () => {
        try {
          await openRun(r.id)
          go("home")
        } catch (e) {
          message(e)
        }
      }
      $("inspectLogs").onclick = () => {
        logId = r.id
        go("logs")
      }
      if ($("reuse"))
        $("reuse").onclick = () => {
          setDraft({ ...r.config, replay: preferences().smooth ? preferences().level : 0 })
          go("config")
        }
    }
    $("records").onclick = (e) => {
      if(e.target.closest("#sortSize")) {
        descending=descending===null?true:!descending
        render()
        $("sortSize").focus()
        return
      }
      const row = e.target.closest("[data-id]")
      if (row) {
        selected = row.dataset.id
        render()
        if (innerWidth <= 860) $("detail").scrollIntoView()
      }
    }
    $("findRun").oninput = render
    $("byStatus").onchange = render
    const load = async () => {
      clearTimeout(timer)
      list = await api("runs?sizes=1")
      if (rev !== revision) return
      render()
      if (list.some((r) => r.active || r.id === "WATCH"))
        timer = setTimeout(() => load().catch(message), 2000)
    }
    async function confirmDelete(r) {
      const info = await api("inspect?id=" + r.id)
      if (rev !== revision) return
      modal(
        "永久删除此试验？",
        "<h3>" +
          html(r.config.name) +
          "</h3><small>" +
          html(info.folder) +
          "</small><p>将删除整个试验目录（" +
          size(info.size) +
          '），包括参数、日志、检查点和计算结果。删除后无法恢复。</p><div class="buttons"><button class="action" id="keepRun">取消</button><button class="action danger" id="confirmDelete">永久删除</button></div><p role="alert" id="deleteError"></p>',
      )
      $("keepRun").focus()
      $("keepRun").onclick = () => $("panel").close()
      $("confirmDelete").onclick = async () => {
        $("confirmDelete").disabled = true
        try {
          await api("delete?id=" + r.id, { confirm: r.id, folder: info.folder })
          $("panel").close()
          list = list.filter((item) => item.id !== r.id)
          selected = null
          if (rev === revision) render()
          await afterDelete(r.id, list)
          notify("已删除试验「" + r.config.name + "」")
          if (rev === revision) await load()
        } catch (e) {
          if ($("deleteError")) $("deleteError").textContent = e.message
          notify(e.message)
        }
      }
    }
    $("reload").onclick = () => load().catch(message)
    await load()
  }
  async function logPage() {
    const rev = revision,
      list = await api("runs")
    if (rev !== revision) return
    if (!list.length) {
      root.innerHTML = header("运行日志", "暂无试验，请先启动积分。")
      return
    }
    if (!list.some((r) => r.id === logId)) logId = current()?.id || list[0].id
    root.innerHTML =
      header(
        "运行日志",
        "进程输出与逐日诊断",
        '<select id="logSelect" aria-label="选择日志">' +
          list
            .map(
              (r) =>
                '<option value="' +
                html(r.id) +
                '">' +
                html(r.config.name) +
                " · " +
                html(r.id) +
                "</option>",
            )
            .join("") +
          "</select>",
      ) +
      '<section class="metrics" id="metrics"></section><div class="logsGrid"><section class="sheet"><div class="filters"><input type="search" placeholder="搜索日志" id="filterLog" aria-label="搜索日志"><label><input id="tailLog" type="checkbox" checked>跟随末尾</label><button id="saveLog">下载日志 ↓</button></div><pre id="console" tabindex="0"></pre><p id="path"></p></section>' +
      '<section class="sheet logSummary"><h2>' +
      glyph("chart") +
      '逐日诊断</h2><canvas id="trend" aria-label="每日最大纬向风扰动曲线"></canvas><div class="dayTable"><table><thead><tr><th>模式日</th><th>累计步数</th><th>最大 |U| (m/s)</th></tr></thead><tbody id="rows"></tbody></table></div><button id="watchRun" class="action">查看试验</button></section></div>'
    $("logSelect").value = logId
    $("tailLog").checked = preferences().tail
    let source = "",
      display = ""
    const draw = () => {
      const q = $("filterLog").value.toLowerCase()
      const view = q
        ? source
            .split("\n")
            .filter((x) => x.toLowerCase().includes(q))
            .join("\n") || "无匹配记录"
        : source || "等待进程输出"
      const log = $("console")
      if (view !== display) {
        const y = log.scrollTop
        display = view
        log.innerHTML = view
          .trimEnd()
          .split(/\r?\n/)
          .map(
            (line, i) =>
              '<span data-n="' +
              String(i + 1).padStart(2, "0") +
              '" class="' +
              (/error|失败|Traceback/i.test(line) ? "issue" : line.startsWith("Day") ? "dayline" : "") +
              '">' +
              html(line).replace(/(Day\s+\d+\/\d+|max\|u\|=\s*[\d.]+)/g, "<b>$1</b>") +
              "</span>",
          )
          .join("\n")
        log.scrollTop = y
      }
      if ($("tailLog").checked) log.scrollTop = log.scrollHeight
    }
    $("logSelect").onchange = (e) => {
      logId = e.target.value
      show()
    }
    $("tailLog").onchange = draw
    $("filterLog").oninput = draw
    $("saveLog").onclick = () => {
      const a = document.createElement("a")
      a.href = URL.createObjectURL(new Blob([source], { type: "text/plain" }))
      a.download = logId + ".log"
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 2000)
    }
    $("watchRun").onclick = async () => {
      try {
        await openRun(logId)
        go("home")
      } catch (e) {
        message(e)
      }
    }
    async function tick() {
      try {
        const r = await api("status?id=" + logId + "&full=1")
        if (rev !== revision) return
        source = r.log + (r.error ? "\n" + r.error : "")
        $("metrics").innerHTML =
          metric("任务状态", stateNames[r.state]) +
          metric("模式日", r.day + " / " + r.config.days) +
          metric("已保存", sampled(r)) +
          metric("计算后端", (backendNames[r.backend] || "—") + (r.threads ? " × " + r.threads : "")) +
          metric("末步时刻", r.latest ? clock(r.latest.seconds) : r.day ? clock(r.day * 86400) : "—")
        trend($("trend"), r.series)
        $("rows").innerHTML = r.series
          .slice()
          .reverse()
          .map(
            (s) =>
              "<tr><td>" + s.day + "</td><td>" + s.steps + "</td><td>" + s.peak.toFixed(2) + "</td></tr>",
          )
          .join("")
        $("path").textContent = r.folder
        draw()
        if (r.active || r.id === "WATCH") timer = setTimeout(tick, 500)
      } catch (e) {
        if (rev === revision) {
          message(e)
          timer = setTimeout(tick, 2200)
        }
      }
    }
    await tick()
  }
  function settingsPage(section = "display") {
    const rev = revision,
      prefs = { ...preferences() }
    const levels = Object.fromEntries(meta.levels.map((l) => [l, l + " hPa"]))
    const fields = Object.fromEntries(Object.entries(vars).map(([k, v]) => [k, v[0]]))
    const categories = [
      ["display", "layers", "显示设置"],
      ["map", "grid", "地图与流线"],
      ["playback", "timer", "运行与回放"],
      ["disk", "save", "本地存储"],
    ]
    const row = (k, label, opts, note = "") => {
      const control = opts
        ? '<select name="' + k + '">' + choices(opts, prefs[k]) + "</select>"
        : '<input type="checkbox" name="' + k + '" ' + (prefs[k] ? "checked" : "") + ">"
      return (
        '<label class="prefRow"><span>' +
        label +
        (note ? "<small>" + note + "</small>" : "") +
        "</span>" +
        control +
        "</label>"
      )
    }
    const block = (name, contents) =>
      '<section class="prefGroup" data-group="' +
      name +
      '"><h2>' +
      categories.find((c) => c[0] === name)[2] +
      "</h2>" +
      contents +
      "</section>"
    const divider = (name) => '<h3 class="subheading">' + name + "</h3>"
    root.innerHTML =
      header(
        "设置",
        "偏好自动保存到当前浏览器",
        '<button class="action" id="restorePrefs">' +
          glyph("refresh") +
          '恢复偏好</button><button class="action act" id="toHome">返回模拟' +
          glyph("arrow") +
          "</button>",
      ) +
      '<div class="prefLayout"><section class="prefNav"><div class="categoryList">' +
      categories
        .map(
          ([k, ico, name]) =>
            '<button type="button" data-pref="' +
            k +
            '">' +
            glyph(ico) +
            name +
            glyph("right") +
            "</button>",
        )
        .join("") +
      "</div>" +
      '<button class="diskBadge" data-pref="disk" id="capacity">正在读取磁盘容量…</button></section>' +
      '<form class="sheet" id="prefs">' +
      block(
        "display",
        row("field", "默认填色变量", fields) +
          row("level", "默认气压层", levels) +
          row(
            "percentile",
            "自动色标范围",
            { 95: "第 95 百分位", 98: "第 98 百分位", 99: "第 99 百分位", 100: "最大值" },
            "取全场有效格点的绝对值，超出范围的值使用端点颜色",
          ) +
          divider("工作区") +
          row("sky", "模拟页星空", { deep: "标准", dim: "微光", black: "关闭" }) +
          row("compact", "紧凑布局", null, "减少列表与表单的行间距") +
          row("tail", "日志自动滚动", null, "打开运行日志时跟随最新输出"),
      ) +
      block(
        "map",
        row("zoom", "初始缩放", { 0.85: "85%", 1: "100%", 1.15: "115%", 1.35: "135%" }) +
          row("grid", "经纬网格") +
          row("tag", "强迫位置标记") +
          row("snap", "选点吸附网格", null, "把中心对齐最近的模式格点，半宽不变") +
          divider("风场流线") +
          row("wind", "显示流线") +
          row("density", "流线密度", { 0.5: "稀疏", 1: "适中", 1.6: "密集" }) +
          row("motion", "流线动画") +
          row("drift", "流线速度", { 0.5: "慢", 1: "标准", 1.75: "快" }, "只改变动画速度"),
      ) +
      block(
        "playback",
        row("display", "实时更新", intervals) +
          row("interval", "结果保存", intervals, "每天保留日平均，按小时或每步会另存瞬时结果") +
          row("netcdf", "自动导出 NetCDF") +
          row("checks", "模式范围检查") +
          divider("回放") +
          row(
            "smooth",
            "流畅回放",
            null,
            "缓存默认气压层的风场和位势高度。40 分钟步长每天约增加 1.7 MiB。",
          ) +
          row("loop", "循环播放") +
          row("rate", "默认倍速", { 0.5: "0.5×", 1: "1×", 2: "2×" }) +
          row(
            "fps",
            "回放帧率",
            { 12: "12 帧 / 秒", 24: "24 帧 / 秒", 30: "30 帧 / 秒", 48: "48 帧 / 秒" },
            "逐日结果按天播放，便于逐帧查看",
          ),
      ) +
      block("disk", '<div id="storage">正在读取目录…</div>') +
      "</form></div>"
    function choose(next) {
      section = next
      root.querySelectorAll("[data-group]").forEach((el) => (el.hidden = el.dataset.group !== next))
      root.querySelectorAll("[data-pref]").forEach((btn) => {
        btn.setAttribute("aria-pressed", String(btn.dataset.pref === next))
        btn.onclick = () => choose(btn.dataset.pref)
      })
    }
    choose(section)
    const form = $("prefs")
    form.onsubmit = (e) => e.preventDefault()
    form.onchange = (e) => {
      const el = e.target
      if (!Object.hasOwn(defaultPrefs, el.name)) return
      prefs[el.name] =
        el.type === "checkbox"
          ? el.checked
          : typeof defaultPrefs[el.name] === "number"
            ? +el.value
            : el.value
      applyPreferences(prefs, true)
    }
    $("restorePrefs").onclick = () => {
      applyPreferences(defaultPrefs, true)
      settingsPage(section)
      notify("已恢复默认偏好，存储目录保持不变")
    }
    $("toHome").onclick = () => go("home")
    function displayStorage(info) {
      if (rev !== revision) return
      const locations = [...new Set([info.default, ...info.recent])].filter((p) => p !== info.root)
      $("capacity").innerHTML =
        "<span>" +
        glyph("save") +
        "磁盘可用空间</span><strong>" +
        size(info.free) +
        '</strong><meter min="0" max="1" value="' +
        (1 - info.free / info.total) +
        '"></meter><small>' +
        html(info.root) +
        "</small>"
      $("storage").innerHTML =
        '<label for="rootDir">试验目录</label><div class="pathPicker"><input id="rootDir" spellcheck="false" autocomplete="off" value="' +
        html(info.root) +
        '"><button class="action" type="button" id="browseDir">浏览…</button></div>' +
        "<p>新试验将保存到这里，档案列表也会切换到此目录。原有文件留在原处，可随时切回。</p>" +
        '<p id="pathStatus" role="status"></p><div class="buttons"><button type="button" id="openLibrary">查看试验档案</button><button class="action act" type="button" id="saveDir">应用目录</button></div>' +
        (locations.length
          ? divider("可切换的目录") +
            locations
              .map(
                (p, i) =>
                  '<button class="recentPath" type="button" data-path="' +
                  i +
                  '">' +
                  glyph("archive") +
                  "<span>" +
                  html(p) +
                  "</span>" +
                  glyph("right") +
                  "</button>",
              )
              .join("")
          : "")
      const input = $("rootDir"),
        save = $("saveDir"),
        status = $("pathStatus"),
        browse = $("browseDir")
      const check = () => (save.disabled = !input.value.trim() || input.value.trim() === info.root)
      input.oninput = check
      check()
      $("openLibrary").onclick = () => go("archive")
      browse.onclick = async () => {
        browse.disabled = true
        try {
          const res = await api("folder", {})
          if (res.folder) {
            input.value = res.folder
            check()
          }
        } catch (e) {
          status.textContent = e.message
        } finally {
          browse.disabled = false
        }
      }
      root.querySelectorAll(".recentPath").forEach(
        (b) =>
          (b.onclick = () => {
            input.value = locations[+b.dataset.path]
            check()
            save.focus()
          }),
      )
      save.onclick = async () => {
        save.disabled = true
        status.textContent = "正在检查目录…"
        try {
          const updated = await changeStorage(input.value.trim())
          displayStorage(updated)
          notify("已切换试验目录，原文件保留在原处")
        } catch (e) {
          status.textContent = e.message
          check()
        }
      }
    }
    api("storage")
      .then(displayStorage)
      .catch((e) => {
        if (rev === revision) $("storage").textContent = $("capacity").textContent = e.message
      })
  }
  for (const key of ["home", "config", "archive", "logs", "settings"])
    $(key).onclick = () => {
      if (key === "logs") logId = current()?.id
      go(key)
    }
  addEventListener("hashchange", show)
  if (route() !== "home") show()
  return {
    go,
    get tab() {
      return tab
    },
  }
}
