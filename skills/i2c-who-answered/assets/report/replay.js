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
  if (isSwitch(e)) return "选通 " + hex(e.mask);
  return (isRead(e) ? "读取 " : "写入 ") + hex(addr7(e));
}
function timeline(list) {
  const c = test();
  const button = $("cases");
  const index = num(state.test+1) + " / " + num(view().cases.length);
  button.replaceChildren(icon("cases"),span(c.name,"case-name"),mono(index),icon("down",15));
  button.title = "选择测试 · " + c.name + " · " + verdictName(c.verdict);
  $("counter").textContent = num(state.pos+1)+" / "+num(list.length);
  $("prev").disabled = state.pos === 0;
  $("next").disabled = state.pos === list.length-1;
  $("play").disabled = list.length < 2;
  $("jump").hidden = !fail(c);
  const flow = $("flow");
  const keepFocus = flow.contains(document.activeElement);
  const groups = [];
  let lastStep = -1;
  for (const [i,e] of list.entries()) {
    if (lastStep !== e.step) {
      lastStep = e.step;
      const sideName = side(c.sequence[e.step]) + "侧 · " + e.expected;
      groups.push(el("div","group",span(sideName,"call-name")));
    }
    const name = short(e);
    const part = el("button", "event" + (fail(e) ? " fault" : ""), mono(num(i+1)),span(name));
    part.setAttribute("aria-current", String(i === state.pos));
    part.setAttribute("aria-label", "第 "+(i+1)+" 项 "+name+" · "+verdictName(e.verdict));
    part.title = verdictName(e.verdict) + (e.line ? " · "+e.file+":"+e.line : "");
    if (fail(e)) part.append(icon("alert",15));
    part.onclick = () => goTo(i);
    groups[groups.length-1].append(part);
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
  const list = stops(test()), e = list[state.pos];
  headline(e);
  drawCircuit(e);
  timeline(list);
  showInspector(e);
}
function selectPane(pane) {
  state.pane = pane;
  showInspector(stops(test())[state.pos]);
}
function goTo(pos) {
  stopPlayback();
  state.pos = Math.max(0,Math.min(pos,stops(test()).length-1));
  renderPanel();
}
function selectCase(i) {
  state.test = i;
  state.pane = "event";
  const bad = firstIssue(test());
  goTo(bad < 0 ? stops(test()).length - 1 : bad);
}
function chooseCase() {
  const table = el("div","list");
  const fields = report.after ? ["before", "after"] : ["before"];
  const countHead = key => (key === "before" ? "原始 " : "副本 ") + count(report[key]);
  table.append(el("div","test-row small",span("选择用例"), ...fields.map(k => span(countHead(k)))));
  view().cases.forEach((c,i) => {
    const option = el("button","test-row",el("span","test-name", mono(num(i+1)), span(c.name)));
    if (i === state.test) option.setAttribute("aria-current","true");
    for (const key of fields) {
      const other = report[key].cases[i];
      const ok = !fail(other);
      option.append(el("span", ok ? "good" : "bad", icon(ok?"tick":"alert",15),verdictName(other.verdict)));
    }
    option.onclick = () => { $("dialog").close(); selectCase(i); };
    table.append(option);
  });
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
  for (const key of ["before","after"]) $(key).setAttribute("aria-pressed",key===stage);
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
  $("stages").hidden = false;
  const v = report.verification;
  const note = report.verified ? "回归通过" : "回归未通过";
  const info = v ? v.passed+" / "+v.total : "";
  $("regression").classList.add(report.verified?"good":"bad");
  $("regression").append(icon(report.verified?"check":"alert",15), note, mono(info), icon("right",14));
}
const first = view().cases.findIndex(fail);
selectCase(first < 0 ? 0 : first);
