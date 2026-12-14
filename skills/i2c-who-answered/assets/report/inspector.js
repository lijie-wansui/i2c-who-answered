function outcome(e) {
  if (isInjected(e)) return isSwitch(e) ? "模拟选通失败，保留原通道" : "模拟读失败，传感器未应答";
  const nack = state.injection && test().events.find(isInjected);
  if (nack && e.step > nack.step && e.expected === nack.expected &&
      isRead(e) && e.responders[0] === e.expected && !fail(e))
    return "重试已读到目标器件";
  if (e.verdict === "WRONG_DEVICE") {
    return e.status === 0 && isRead(e) ? "通信成功，读错了器件" : "应答器件与目标不符";
  }
  if (e.verdict === "MULTIPLE") return "多颗器件可能同时应答";
  if (e.verdict === "NO_ACK") return "没有器件应答";
  if (e.verdict === "DATA_MISMATCH") return "返回值与回放数据不符";
  if (fail(e)) return verdictName(e.verdict);
  if (e.check) return "本次调用通过";
  if (isSwitch(e) && isRead(e)) return "已读取开关控制字";
  if (isSwitch(e)) return e.mask ? "开关已更新选通状态" : "开关已断开全部通道";
  if (isRead(e)) return "读取成功，器件匹配";
  return "写入事务完成";
}
function explain(e) {
  const want = sensor(e.expected);
  const actual = sensor(e.responders[0]);
  if (e.verdict === "WRONG_DEVICE" && want && actual) {
    const same = want.address === actual.address;
    return "目标 " + want.ref + " 接在 " + channel(want.channel) + "，当前由 "
      + channel(actual.channel) + " 的 " + actual.ref + " 应答。"
      + (same ? "两者地址相同，仅凭 ACK 无法区分。" : "请核对请求地址与通道。");
  }
  if (e.verdict === "MULTIPLE") return "多颗可达器件匹配该地址，无法确定唯一应答者。模拟返回的合成字节不可信。";
  if (isInjected(e)) {
    const status = test().results[e.step]?.status;
    const failure = isSwitch(e) ? "注入选通 NACK，保留原通道。" : "注入读取 NACK，当前读数无效。";
    if (status === 0) return failure + "采集函数仍返回 HAL_OK，请检查错误处理。";
    return failure + "采集函数返回 " + statusName(status) + "。继续回放可检查重试结果。";
  }
  if (e.verdict === "NO_ACK" && isSwitch(e)) return e.detail || "开关未应答，本次写入未改变选通状态。";
  if (e.verdict === "NO_ACK") return !e.mask && want
    ? "开关的所有通道均已断开，无法访问下游的 " + want.ref + "。"
    : "当前路径中没有匹配该地址的器件，请核对选通状态和地址。";
  if (e.verdict === "INVALID_ADDRESS") return e.detail || "请核对传给 HAL 的设备地址及左移方式。";
  if (e.verdict === "NO_READ") return "本轮采集没有记录到有效的读事务。";
  if (e.verdict === "DATA_MISMATCH") return "请核对采集函数中的数据转换和最终返回值。";
  if (fail(e)) return e.detail || verdictName(e.verdict);
  if (isSwitch(e) && isRead(e)) return "开关 " + mux.ref + " 返回当前控制字 " + hex(e.mask) + "。";
  if (isSwitch(e)) return "控制字从 " + hex(e.mask_before) + " 更新为 " + hex(e.mask)
    + "。此次写入由 " + mux.ref + " 应答，采集目标为 " + e.expected + "。";
  if (isRead(e) && actual) return "选通 " + channel(actual.channel) + " 后，只有 " + actual.ref
    + " 能响应地址 " + hex(actual.address) + "，与采集目标一致。";
  return "当前事务未检测到异常。";
}

function headline(e) {
  const bad = fail(e);
  const result = el("div", "conclusion", el("h1", "", outcome(e)));
  if (e.status != null) {
    const ok = e.status === 0;
    const badge = el("span", "status mono " + (ok?"good":"bad"),
      icon(ok ? "check":"alert",15),statusName(e.status));
    badge.title = e.check ? "采集函数的返回状态" : "模拟 HAL 调用的返回状态";
    result.append(badge);
  }
  const place = side(test().sequence[e.step]) + "侧";
  const request = e.verdict === "INVALID_ADDRESS" ? "HAL 参数 " + hex(e.address)
    : (opNames[e.op] || e.op) + " " + hex(addr7(e)) + (e.reg == null ? "" : " · 寄存器 " + hex(e.reg));
  const line = el("div","caption",span("第 " + (e.step+1) + " 次采集 · " + place),
    span(e.check ? "调用结果" : request));
  if (e.file && e.line) line.append(mono(e.file+":"+e.line));
  $("headline").className = bad ? "is-fault" : "";
  $("headline").replaceChildren(result,line);

  function metric(desc, text, ref, cls) {
    const part = sensor(ref);
    const val = el("div","value", mono(part ? shortRef(text) : text));
    if (part) val.append(mono(channel(part.channel)));
    return el("div","metric "+cls,span(desc),val);
  }
  const refs = e.responders;
  const shown = refs.length > 2 ? refs.length+" 颗" : refs.map(ref=>shortRef(ref,5)).join(" + ");
  const display = e.check ? verdictName(e.verdict) : shown || "无应答";
  const target = metric("采集目标",e.expected || "—",e.expected,"expected");
  const actual = metric(e.check ? "结果检查" : isSwitch(e) ? "开关应答" : "实际应答",
    display, refs.length === 1 ? refs[0] : null, bad ? "bad" : "good");
  const stimulus = report.stimulus_raw?.[test().sequence[e.step]];
  const sample = test().results[e.step];
  const lastRead = test().events.filter(event => event.step === e.step && isRead(event)).pop();
  if (Number.isFinite(stimulus)) {
    const temp = sample?.status === 0 && Number.isFinite(sample.raw) &&
      e === lastRead && refs.length === 1 && sensor(refs[0]);
    target.append(span("设定 " + stimulus/16 + " °C", "reading"));
    if (temp) actual.append(span("返回 " + sample.raw/16 + " °C", "reading"));
    else if (isSwitch(e)) actual.append(span("掩码 " + hex(e.mask),"reading"));
    else actual.append(span("返回 —","reading"));
  }
  target.title = e.expected || "—";
  actual.title = refs.join(" + ") || display;
  $("compare").replaceChildren(target, icon("arrow",22), actual);
}

function facts(pairs) {
  const list = el("dl","facts");
  for (const [key,value] of pairs) list.append(el("dt","",key),el("dd","mono",value || "—"));
  return list;
}
function codeLine(line, i, active) {
  const row = el("div",active ? "row active":"row",span(i,"ln"));
  const content = el("code","");
  // Lexical accents only. Never infer C semantics from the displayed snippet.
  for (const token of line.split(/(\/\/.*|"(?:\\.|[^"\\])*"|\b(?:if|else|for|return|const|static|void|int|unsigned|u?int\d+_t|0x[0-9a-fA-F]+[uUlL]*|HAL_I2C_\w+)\b)/g)) {
    if (!token) continue;
    const style = token.startsWith("//") ? "comment" : token.startsWith("HAL_I2C_") ? "hal"
      : /^(?:if|else|for|return|const|static|void|int|unsigned|u?int\d+_t)$/.test(token) ? "kw"
      : /^(?:0x|")/.test(token) ? "literal" : "";
    content.append(style ? span(token,style) : token);
  }
  row.append(content);
  return row;
}

function codeView(e, compact) {
  const lines = view().code.split(/\r?\n/);
  const match = e.file === report.source && e.line > 0 && e.line <= lines.length;
  const panel = el("div", compact ? "snippet" : "source");
  const loc = mono(report.source + (match ? ":"+e.line : ""));
  const top = el("div","file",icon("code",16),loc);
  if (compact) {
    const go = el("button","flat","查看源码",icon("right",14));
    go.onclick = () => selectPane("source");
    top.append(go);
  }
  panel.append(top);
  if (!match && !e.check && e.file) {
    panel.append(el("p","small","调用位置在 " + e.file + ":" + e.line + "，未包含该文件。"));
    if (compact) return panel;
  }
  const doc = el("div","code mono");
  doc.tabIndex = 0;
  const first = compact && match ? e.line : 1;
  const last = compact ? Math.min(lines.length,first+4) : lines.length;
  let finished = 0;
  for (let i=first; i<=last; ++i) {
    const line = lines[i-1];
    const row = codeLine(compact ? line.trimStart() : line, i, match && e.line === i);
    if (finished) {
      if (i > finished + 2 || !line.trim()) break;
      row.classList.add("context");
    }
    doc.append(row);
    if (compact && !finished && (line.includes(";") || i === first+2)) finished = i;
  }
  panel.append(doc);
  return panel;
}
function patchView() {
  const panel = el("div","source");
  const diff = report.patch.split(/\r?\n/);
  const doc = el("div","code mono diff");
  doc.tabIndex = 0;
  let added = 0, removed = 0;
  for (const line of diff) {
    let cls = "";
    if (/^(@@|--- |\+\+\+ )/.test(line)) cls = "meta";
    else if (line.startsWith("+")) {cls="insert"; added++;}
    else if (line.startsWith("-")) {cls="remove"; removed++;}
    doc.append(el("div","row "+cls,line));
  }
  const note = report.verified ? "回归通过" : "尚未通过验证";
  panel.append(el("div","file",mono(report.source),
    span("+"+added,"mono good"),span("−"+removed,"mono bad"),span(note,"diff-note")), doc);
  if (report.analysis) {
    const details = el("details","analysis",el("summary","","模型诊断 · 原始固件"),el("p","note",report.analysis));
    details.open = true;
    panel.append(details);
  }
  return panel;
}
function returned(c,step) {
  const result = c.results[step];
  if (!result) return "无返回记录";
  const temp = result.status === 0 && Number.isFinite(result.raw) ? " · " + result.raw/16 + " °C" : "";
  return statusName(result.status) + temp;
}
function eventView(e) {
  const panel = el("div", "details");
  const box = el("div", "reason", el("p", "explain " + (fail(e)?"warn":"pass"),explain(e)));
  // Link the read back to the last acknowledged control write. A failed
  // attempt (including an injected NACK) never supersedes that selection.
  if (!e.check && (!isSwitch(e) || e.status !== 0)) {
    const list = stops(test());
    for (let i = state.pos - 1; i >= 0; --i) {
      const previous = list[i];
      if (!isSwitch(previous) || previous.op !== "tx" || previous.status !== 0) continue;
      const prior = el("button","flat prior",icon("prev",14),"回看上次选通",
        span("步骤 " + num(i+1) + " · " + side(test().sequence[previous.step]) + "侧 · " + hex(previous.mask),"mono"));
      prior.onclick = () => goTo(i);
      box.append(prior);
      break;
    }
  }
  const pairs = [];
  if (e.check) {
    pairs.push(["采集入口",report.entry],["函数返回",returned(test(),e.step)]);
  } else {
    pairs.push(["HAL 参数",hex(e.address)],["7 位地址",e.verdict==="INVALID_ADDRESS" ? "—" : hex(addr7(e))]);
    if (e.reg != null) pairs.push(["寄存器",hex(e.reg)]);
    if (isRead(e)) pairs.push(["返回字节",bytes(e.reply)]);
    else pairs.push(["发送字节",bytes(e.data)]);
    if (e.reg == null) pairs.push(["通道掩码",hex(e.mask_before)+" → "+hex(e.mask)]);
  }
  const name = e.check ? "调用结果" : apiNames[e.op] || e.op;
  const heading = el("div","function",mono(name));
  if (!e.check) heading.append(span(e.size+" B","mono small"));
  panel.append(heading, facts(pairs), box);
  if (e.check) {
    panel.append(el("p","small","调用级检查独立于 HAL 事务。温度值来自软件回放。"));
  } else {
    panel.append(codeView(e,true));
  }
  return panel;
}
function showInspector(e) {
  const panel = $("inspector");
  for (const button of $("tabs").children) {
    const on = button.dataset.pane === state.pane;
    button.setAttribute("aria-pressed",on);
    if (button.dataset.pane === "patch") button.hidden = !report.patch;
  }
  panel.replaceChildren(state.pane === "patch" ? patchView() :
    state.pane === "source" ? codeView(e,false) : eventView(e));
  panel.scrollTop = 0;
  focusCode();
}
function focusCode() {
  const panel = $("inspector");
  const current = panel.querySelector(".active");
  if (state.pane === "patch") {
    const edit = panel.querySelector(".insert,.remove");
    if (edit) centerIn(edit.parentNode,edit,true);
  } else if (current && state.pane === "source") {
    const pane = current.parentNode;
    centerIn(pane,current,true);
    const api = current.querySelector(".hal");
    if (api) centerIn(pane,api,false);
  }
}
window.addEventListener("resize", focusCode);

function records() {
  const contents = [];
  const counts = [["原始固件",count(report.before)+" 例通过"]];
  if (report.after) counts.push(["修复副本",count(report.after)+" 例通过"]);
  const v = report.verification;
  if (v) counts.push(["扩展回归",v.passed+" / "+v.total+" 通过"],["回归方式",v.mode]);
  if (report.patch) counts.push(["补丁结论",report.verified ? "验证通过":"尚未通过验证"]);
  contents.push(facts(counts));
  if (v?.checks?.length) {
    const details = el("details","checks",el("summary","","查看 "+v.checks.length+" 项回归结果"));
    const checks = el("table","calls");
    for (const x of v.checks) {
      const row = el("tr","",el("td","",x.test),el("td",fail(x) ? "bad" : "good",verdictName(x.verdict)));
      checks.append(row);
    }
    details.append(checks);
    contents.push(details);
  }
  contents.push(...injectionButtons());
  if (report.intent) contents.push(el("h3","","测点约定"),el("p","note",report.intent));
  const run = el("table","calls");
  const tr = (...data) => el("tr","",...data.map(x => el("td","",x)));
  run.append(tr("采集","目标","函数返回值","判定"));
  test().sequence.forEach((s,i) => {
    const result = test().results[i];
    const label = result?.verdict ? span(verdictName(result.verdict),fail(result) ? "bad" : "good") : "—";
    run.append(tr(num(i+1), side(s)+"侧 "+targets[s], mono(returned(test(),i)),label));
  });
  const kind = state.injection ? "副本 · "+state.injection.name : state.stage === "before" ? "原始固件" : "修复副本";
  contents.push(el("h3","",kind+" · "+test().name),run);
  if (report.plan_reason) contents.push(el("h3","","用例设计"),el("p","note",report.plan_reason));
  if (report.error) contents.push(el("h3","","本轮验证未完成"),el("p","note",report.error));
  if (report.analysis) contents.push(el("h3","","模型诊断 · 原始固件"),el("p","note",report.analysis));
  const info = [["工程",report.board],["源文件",report.source],["函数",report.entry],
    ["模型",report.model || "未记录"],["网表 SHA-256",report.netlist_sha256],
    ["源文件 SHA-256",report.source_sha256]];
  if (report.after?.source_sha256) info.push(["副本 SHA-256",report.after.source_sha256]);
  contents.push(el("h3","","运行依据"),facts(info),
    el("p","small","报告回放运行 C 代码时记录的模拟 HAL 调用。应答器件由网表、地址和开关状态推导。温度、状态和数据来自软件模拟，未进行实板测量。"));
  showDialog("核验记录",...contents);
}
$("records").onclick = records;
$("regression").onclick = records;
