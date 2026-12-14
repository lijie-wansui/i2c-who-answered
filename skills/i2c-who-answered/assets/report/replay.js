// Keep navigation local to each scroller. The document must not jump when a
// transaction far along a trace is selected on a phone or a small laptop.
function centerIn(outer, inner, vertical) {
  const a = outer.getBoundingClientRect(), b = inner.getBoundingClientRect();
  const start = vertical ? "top" : "left";
  const size = vertical ? "height" : "width";
  outer[vertical ? "scrollTop" : "scrollLeft"] += b[start]-a[start]+(b[size]-a[size])/2;
}
function short(e) {
  if (e.check) return "返回检查";
  if (isSwitch(e) && !isRead(e)) return e.status ? "选通失败" : "选通 " + hex(e.mask);
  if (isInjected(e) && isRead(e)) return "读取 NACK";
  if (e.verdict === "INVALID_ADDRESS") return "地址无效";
  return (isRead(e) ? "读取 " : "写入 ") + hex(addr7(e));
}
function timeline(list) {
  const c = test();
  const button = $("cases");
  const index = state.resume ? "NACK" : num(state.test+1) + " / " + num(view().cases.length);
  button.replaceChildren(icon("cases"),span(c.name,"case-name"),mono(index),icon("down",15));
  button.title = "选择测试 · " + c.name + " · " + verdictName(c.verdict);
  $("counter").textContent = "步骤 "+num(state.pos+1)+" / "+num(list.length);
  $("prev").disabled = state.pos === 0;
  $("next").disabled = state.pos === list.length-1;
  $("play").disabled = list.length < 2;
  const injected = list.some(isInjected);
  $("jump").hidden = !fail(c) && !injected;
  $("jump").lastChild.textContent = injected ? "定位 NACK" : "首个异常";
  const flow = $("flow");
  const keepFocus = flow.contains(document.activeElement);
  const groups = [];
  let lastStep = -1;
  for (const [i,e] of list.entries()) {
    if (lastStep !== e.step) {
      lastStep = e.step;
      const title = span(side(c.sequence[e.step]) + "侧 · 目标 " + shortRef(e.expected),"call-name");
      title.title = e.expected;
      const result = c.results[e.step];
      if (result?.status === 0 && Number.isFinite(result.raw)) {
        const prefix = result.verdict === "MULTIPLE" ? "合成值 " : "返回 ";
        const reading = span(prefix+result.raw/16+" °C", result.verdict && fail(result) ? "bad" : "");
        title.append(reading);
      }
      groups.push(el("div","group",title,el("div","steps")));
    }
    const name = short(e);
    const part = el("button", "event" + (fail(e) ? " fault" : ""), mono(num(i+1)),span(name));
    part.setAttribute("aria-current", String(i === state.pos));
    part.setAttribute("aria-label", "第 "+(i+1)+" 项 "+name+" · "+verdictName(e.verdict));
    part.title = verdictName(e.verdict) + (e.line ? " · "+e.file+":"+e.line : "");
    if (isRead(e) && e.responders.length) {
      const refs = e.responders.length > 2 ? e.responders.length+" 颗" : e.responders.map(ref=>shortRef(ref)).join(" + ");
      part.append(span("→ "+refs,"which mono"));
      part.title += " · " + e.responders.join(" + ");
    }
    if (fail(e)) part.append(icon("alert",15));
    part.onclick = () => goTo(i);
    groups.at(-1).lastElementChild.append(part);
  }
  const oldLeft = flow.scrollLeft;
  flow.replaceChildren(...groups);
  flow.scrollLeft = oldLeft;
  const current = flow.querySelector('[aria-current="true"]');
  if (keepFocus) current.focus({preventScroll:true});
  const a = flow.getBoundingClientRect(), b = current.getBoundingClientRect();
  if (b.left < a.left || b.right > a.right) centerIn(flow,current,false);
}
function renderPanel() {
  $("stages").hidden = !report.after || !!state.resume;
  $("injected").hidden = !state.resume;
  if (state.injection) $("injected").querySelector("b").textContent = "副本 · "+state.injection.name;
  for (const key of ["before","after"]) $(key).setAttribute("aria-pressed",key===state.stage);
  const list = stops(test()), e = list[state.pos];
  headline(e);
  drawCircuit(e);
  timeline(list);
  showInspector(e);
}
function selectPane(pane) {
  stopPlayback();
  state.pane = pane;
  showInspector(stops(test())[state.pos]);
}
function goTo(pos) {
  stopPlayback();
  state.pos = Math.max(0,Math.min(pos,stops(test()).length-1));
  renderPanel();
}
function selectCase(i) {
  state.resume = null;
  state.injection = null;
  state.test = i;
  state.pane = "event";
  const bad = firstIssue(test());
  goTo(bad < 0 ? stops(test()).length - 1 : bad);
}
function injectionButtons() {
  return injections.filter(item => item !== state.injection).map(item => {
    const button = el("button","outline inject",icon("play",14),"回放故障注入 · "+item.name);
    button.dataset.injection = item.key;
    button.onclick = () => {
      $("dialog").close();
      state.resume ??= {stage:state.stage,pane:state.pane,pos:state.pos};
      state.injection = item;
      state.stage="after";
      state.pane="event";
      goTo(Math.max(0,firstIssue(test())));
    };
    return button;
  });
}
$("resume").onclick = () => {
  Object.assign(state,state.resume);
  state.resume=null;
  state.injection=null;
  goTo(state.pos);
};
function chooseCase() {
  const table = el("div","list");
  const fields = report.after ? ["before", "after"] : ["before"];
  const countHead = key => (key === "before" ? "原始 " : "副本 ") + count(report[key]);
  table.append(el("div","test-row small",span("选择用例"), ...fields.map(k => span(countHead(k)))));
  view().cases.forEach((c,i) => {
    const option = el("button","test-row",el("span","test-name", mono(num(i+1)), span(c.name)));
    if (!state.resume && i === state.test) option.setAttribute("aria-current","true");
    for (const key of fields) {
      const other = report[key].cases[i];
      const ok = !fail(other);
      option.append(el("span", ok ? "good" : "bad", icon(ok?"tick":"alert",15),verdictName(other.verdict)));
    }
    option.onclick = () => { $("dialog").close(); selectCase(i); };
    table.append(option);
  });
  table.append(...injectionButtons());
  showDialog("测试用例", table, el("p","small","每条序列从复位状态开始，序列中的各次采集共享开关状态。数字为通过数与用例总数。"));
}

// A patch may insert a missing switch write. Match the operation in the same
// sampling call, not the old event index, so two read results stay comparable.
function selectStage(stage) {
  if (stage === state.stage) return;
  const prev = stops(test());
  const anchor = prev[state.pos];
  const matches = e => e.step === anchor.step && e.op === anchor.op;
  const occurrence = prev.slice(0,state.pos+1).filter(matches).length;
  state.stage = stage;
  const list = stops(test());
  const match = list.filter(matches)[occurrence-1] || list.filter(e=>e.step===anchor.step).pop();
  goTo(match ? list.indexOf(match) : list.length-1);
}
function transport() {
  $("play").setAttribute("aria-label",state.timer ? "暂停" : "播放");
  $("play").replaceChildren(icon(state.timer ? "pause" : "play"));
  $("diagram").classList.toggle("playing",!!state.timer);
}
function stopPlayback() {
  clearInterval(state.timer);
  state.timer = null;
  transport();
}
function togglePlay() {
  if (state.timer) return stopPlayback();
  const last = stops(test()).length - 1;
  if (last <= 0) return;
  if (state.pos === last) goTo(0);
  state.timer = setInterval(() => {
    state.pos++;
    renderPanel();
    if (state.pos >= last) stopPlayback();
  }, 1700);
  transport();
}

for (const el of document.querySelectorAll("[data-pane]")) el.onclick = () => selectPane(el.dataset.pane);
for (const el of document.querySelectorAll("[data-stage]")) el.onclick = () => selectStage(el.dataset.stage);
$("cases").onclick = chooseCase;
$("prev").onclick = () => goTo(state.pos - 1);
$("next").onclick = () => goTo(state.pos + 1);
$("jump").onclick = () => { state.pane="event"; goTo(firstIssue(test())); };
$("play").onclick = togglePlay;
document.addEventListener("keydown", event => {
  if ($("dialog").open || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const key = event.key;
  if (key === "ArrowLeft" || key === "ArrowRight") goTo(state.pos + (key === "ArrowLeft"?-1:1));
  else if (key === " " && !event.target.closest('button,[role="button"]')) togglePlay();
  else return;
  event.preventDefault();
});
phone.addEventListener("change",() => drawCircuit(stops(test())[state.pos]));

document.title = (report.title || "谁在应答？") + " · " + report.source;
$("boardName").textContent = report.board;
$("boardName").title = report.board;
$("origin").textContent = report.source + "  /  " + report.entry + "()"
  + (report.netlist_sha256 ? "  ·  网表 " + report.netlist_sha256.slice(0,12) : "");
if (report.after) {
  if (!report.verified) $("after").textContent = "候选";
  const v = report.verification;
  const note = report.verified ? "扩展回归" : "未通过验证";
  const info = v && report.verified ? v.passed+" / "+v.total : "";
  $("regression").classList.add(report.verified?"good":"bad");
  $("regression").append(icon(report.verified?"check":"alert",15), note, mono(info), icon("right",14));
}
const first = view().cases.findIndex(fail);
selectCase(first < 0 ? 0 : first);
