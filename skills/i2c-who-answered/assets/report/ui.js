"use strict";
// The report is a recording. Never interpret net names, C source or model output as HTML.
const report = JSON.parse(document.querySelector("#record").textContent);
const {topology, targets} = report;
const {mcu, mux, sensors} = topology;
const $ = id => document.getElementById(id);
const el = (tag, cls, ...nodes) => {
  const item = document.createElement(tag);
  if (cls) item.className = cls;
  item.append(...nodes);
  return item;
};
const span = (text, cls = "") => el("span", cls, text);
const mono = text => span(text, "mono");
function svg(tag, attrs, ...children) {
  const v = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attrs)) v.setAttribute(name, value);
  v.append(...children);
  return v;
}
function icon(name, size = 18) {
  const paths = {
    records: "M6 3H15L19 7V21H5V3ZM9 9H12M9 13H15M9 17H15",
    download: "M12 3V15M7 10L12 15L17 10M4 15V20H20V15",
    network: "M2 10H6V14H2ZM18 4H22V8H18ZM18 16H22V20H18ZM6 12H10L15 6H18M10 12L15 18H18",
    pins: "M6 6H18V18H6ZM10 3V6M14 3V6M10 18V21M14 18V21M3 10H6M3 14H6M18 10H21M18 14H21M10 10H14V14H10Z",
    prev: "M6 5V19M18 5L9 12L18 19Z", next: "M18 5V19M6 5L15 12L6 19Z",
    play: "M6 4L19 12L6 20Z", pause: "M6 5H9V19H6ZM15 5H18V19H15Z",
    focus: "M4 9V4H9M15 4H20V9M20 15V20H15M9 20H4V15M15 12A3 3 0 1 0 9 12A3 3 0 1 0 15 12",
    close: "M6 6L18 18M18 6L6 18", tick: "M4 12L9 17L20 6",
    down: "M6 9L12 15L18 9", right: "M9 6L15 12L9 18", arrow: "M4 12H20M14 6L20 12L14 18",
    code: "M7 7L2 12L7 17M17 7L22 12L17 17M15 3L9 21",
    alert: "M12 4L22 20H2L12 4ZM12 10V14M12 17H12.01",
    cases: "M4 6H5M4 12H5M4 18H5M9 6H20M9 12H20M9 18H20",
    check: "M22 12A10 10 0 1 1 2 12A10 10 0 1 1 22 12M8 12L11 15L16 9"
  };
  return svg("svg", {width:size, height:size, viewBox:"0 0 24 24", "aria-hidden":"true",
    fill:["play", "pause"].includes(name) ? "currentColor" : "none",
    stroke:"currentColor", "stroke-width":1.8, "stroke-linejoin":"round", "stroke-linecap":"round"
  }, svg("path", {d:paths[name]}));
}
for (const elem of document.querySelectorAll("[data-icon]")) elem.prepend(icon(elem.dataset.icon));

const verdictLabels = {
  PASS:"通过", WRONG_DEVICE:"器件错读", MULTIPLE:"多器件应答风险", NO_ACK:"无应答",
  INVALID_ADDRESS:"地址参数无效", UNSUPPORTED:"超出模拟范围", NO_READ:"未执行读取",
  HAL_ERROR:"调用失败", DATA_MISMATCH:"数据不一致", RECOVERY_FAILED:"故障恢复失败"
};
const opNames = {tx:"写", rx:"读", mem_write:"写", mem_read:"读"};
const apiNames = {
  tx:"HAL_I2C_Master_Transmit", rx:"HAL_I2C_Master_Receive",
  mem_write:"HAL_I2C_Mem_Write", mem_read:"HAL_I2C_Mem_Read"
};
const verdictName = key => verdictLabels[key] || key;
const statusName = code => ["HAL_OK", "HAL_ERROR", "HAL_BUSY", "HAL_TIMEOUT"][code] ?? String(code);
const hex = n => Number.isInteger(n) ? "0x" + n.toString(16).toUpperCase().padStart(2, "0") : "—";
const bytes = values => values?.length ? values.map(n => hex(n).slice(2)).join(" ") : "—";
const num = n => String(n).padStart(2, "0");
const sensor = ref => sensors.find(s => s.ref === ref);
const side = n => ["左", "右"][n] ?? ("测点 " + n);
const channel = n => "CH" + n;
const shortRef = (ref, size=8) => ref.length <= size ? ref : ref.slice(0,size-3)+"…"+ref.slice(-2);
const isRead = e => e.op === "rx" || e.op === "mem_read";
const addr7 = e => Math.floor(e.address / 2);
const isSwitch = e => addr7(e) === mux.address;
const channels = mask => Array.from({length:8}, (_, i) => i).filter(i => (mask >> i) & 1);
const route = mask => channels(mask).map(channel).join(" + ") || "全部断开";
const fail = c => c.verdict !== "PASS";
const count = view => view.cases.filter(c => !fail(c)).length + " / " + view.cases.length;
const injections = [
  {key:"fault_injection", name:"第二次选通 NACK", type:"select"},
  {key:"read_fault", name:"传感器读取 NACK", type:"read"}
].filter(item => report.after && report.verification?.[item.key]);
const state = {stage:"before", pane:"event", test:0, pos:0, timer:null, resume:null, injection:null};
const view = () => report[state.stage];
const test = () => state.injection ? report.verification[state.injection.key] : view().cases[state.test];
function isInjected(event) {
  if (!state.injection || event.verdict !== "NO_ACK") return false;
  if (event.injected) return event.injected === state.injection.type;
  // Early traces only had one fault scenario and no event-level marker.
  return !report.verification.read_fault && state.injection.type === "select"
    && event.op === "tx" && isSwitch(event);
}

// A bad result from the C function can occur after a successful exchange, or
// without any bus traffic. Give that check its own timeline stop, not a fake read.
function stops(c) {
  const steps = [];
  let i = 0;
  for (const [step, sideIndex] of c.sequence.entries()) {
    const result = c.results[step];
    const verdict = result?.verdict ?? (step === (c.first_step ?? 0) ? c.verdict : "PASS");
    let matched = false;
    const start = i;
    while (i < c.events.length && c.events[i].step === step) {
      const event = c.events[i++];
      matched ||= event.verdict === verdict;
      steps.push(event);
    }
    if (i === start || (verdict !== "PASS" && !matched)) {
      steps.push({check:true, step, verdict, mask:steps.at(-1)?.mask ?? 0,
        detail:result?.detail, expected:targets[sideIndex], responders:[], status:result?.status});
    }
  }
  return steps;
}
function firstIssue(c) {
  const list = stops(c);
  const nack = list.findIndex(isInjected);
  if (nack >= 0) return nack;
  if (!fail(c)) return -1;
  const index = list.findIndex(e => e.verdict === c.verdict &&
    (c.first_step == null || c.first_step === e.step));
  return index < 0 ? list.findIndex(fail) : index;
}
function showDialog(title, ...elements) {
  stopPlayback();
  $("dialogTitle").textContent = title;
  $("dialogBody").replaceChildren(...elements);
  if (!$("dialog").open) $("dialog").showModal();
  $("dialogBody").scrollTop = 0;
}
$("close").onclick = () => $("dialog").close();
$("dialog").onclick = e => {
  if (e.target === $("dialog")) {
    const rect = e.target.getBoundingClientRect();
    if (e.clientX < rect.left || e.clientY < rect.top || e.clientX > rect.right || e.clientY > rect.bottom)
      e.target.close();
  }
};
$("download").onclick = () => {
  const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], {type:"application/json"}));
  const a = el("a");
  a.download = "who-answered.json";
  a.href = url;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
};
