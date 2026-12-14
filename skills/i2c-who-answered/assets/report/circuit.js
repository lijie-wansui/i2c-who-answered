// The order follows the netlist, not the left/right labels in the user's intent.
const branches = sensors.slice().sort((a,b) => a.channel - b.channel);
const phone = matchMedia("(max-width: 630px)");
// Keep the comparison legible even on boards with a long chain of probes.
// All responders stay in the recording and in the wiring inspector.
function focusedPair(e) {
  if (branches.length === 2) return branches;
  const refs = new Set();
  for (const ref of [e.expected, ...e.responders, ...targets]) {
    if (sensor(ref)) refs.add(ref);
    if (refs.size === 2) break;
  }
  return branches.filter(p => refs.has(p.ref));
}
function wiringDialog(ref) {
  const rows = [];
  const event = stops(test())[state.pos];
  for (const part of [mcu, mux, ...branches]) {
    const role = part === mcu ? "主控" : part === mux ? "上游开关"
      : channel(part.channel) + " · " + branchState(event,part).tag;
    const links = part === mcu || part === mux
      ? [["SCL",part.scl],["SDA",part.sda]]
      : [["SC" + part.channel + " → SCL",part.scl],["SD" + part.channel + " → SDA",part.sda]];
    if (part.straps) links.push(["A2 / A1 / A0", ["A2","A1","A0"].map(k=>part.straps[k]).join(" / ")]);
    if (part.add0) links.push(["ADD0",part.add0]);
    const row = el("section", "net-row" + (ref === part.ref ? " chosen" : ""),
      el("strong", "", mono(part.ref), " · ", part.part, span(role, "tag")));
    if (part !== mcu) row.append(span("设备地址"),mono(hex(part.address)));
    for (const [pin, net] of links) row.append(span(pin, "mono"), mono(net));
    rows.push(row);
  }
  showDialog("网表接线", el("p", "small", "主控显示端口，开关与各支路显示网络名。地址均为 7 位。"), ...rows);
  const selected = $("dialogBody").querySelector(".chosen");
  if (selected) centerIn($("dialogBody"),selected,true);
}
$("wiring").onclick = () => wiringDialog();
const label = (x, y, value, cls = "") => svg("text", {x,y,class:cls}, String(value));
const path = d => svg("path", {d});

// Each orthogonal bend offsets the corner of the second wire as well as its ends.
function cables(x1, y1, x2, y2, color, direction, via = null) {
  const g = svg("g", {class:"trace " + color});
  const bend = Math.sign(y2-y1);
  for (const offset of [-9, 9]) {
    const a = y1+offset, b = y2+offset;
    const turn = (via ?? (x1+x2)/2) - bend*offset;
    const d = bend ? "M"+x1+" "+a+" H"+(turn-10)+" q10 0 10 "+(bend*10)+
      " V"+(b-bend*10)+" q0 "+(bend*10)+" 10 "+(bend*10)+" H"+x2
      : "M"+x1+" "+a+" H"+x2;
    g.append(path(d));
    if (direction) {
      const sign = offset < 0 ? 1 : direction;
      g.append(svg("path", {d, class:sign === 1 ? "pulse" : "pulse back"}));
      const x = bend ? x2 - 36 : (x1+x2)/2;
      g.append(svg("path", {class:"arrow", d:"M"+(x-sign*4)+" "+(b-4)+" l"+(sign*5)+" 4 l"+(-sign*5)+" 4"}));
    }
  }
  return g;
}
function chip(part, x, y, w, h, labelText, tone, small = false) {
  const type = part === mcu ? "master" : part === mux ? "switcher" : "probe";
  const g = svg("g", {transform:"translate("+x+" "+y+")", class:"chip "+type+" "+tone,
    role:"button", tabindex:0, "aria-label":part.ref+" "+part.part+" "+labelText+"，查看接线"});
  const l = -w/2, t = -h/2;
  const pitch = Math.min(15, Math.floor(h/8));
  for (let n=-3; n<=3; n++) {
    for (const x of [l-5, -l]) g.append(svg("rect", {x,y:n*pitch-2,width:5,height:4,rx:1,class:"lead"}));
  }
  g.append(svg("rect", {x:l,y:t,width:w,height:h,rx:9,class:"package"}));
  const inset = small ? 12 : 16;
  const right = -l-inset;
  g.append(label(l+inset, -25, shortRef(part.ref,5), "ref"),
    label(right, -25, part === mcu ? "主控" : hex(part.address), "addr end"),
    label(l+inset, 4, shortRef(part.part,13), "part"),
    svg("circle", {cx:l+inset+4,cy:29,r:3.5}),
    label(l+inset+15, 29, labelText, "role"));
  g.append(svg("title", {}, part.ref+" · "+part.part+" · "+labelText+" · 点击查看接线"));
  g.onclick = () => wiringDialog(part.ref);
  g.onkeydown = event => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      event.stopPropagation();
      g.onclick();
    }
  };
  return g;
}
function branchState(e, part) {
  const target = e.expected === part.ref;
  const reply = e.responders.includes(part.ref);
  const open = (e.mask >> part.channel) & 1;
  if (reply) {
    const multiple = e.responders.length > 1;
    const ok = !multiple && target && !fail(e);
    return {tone:ok ? "hit" : "fault", tag:multiple ? (target ? "目标 · 应答" : "共同应答")
      : (ok ? "命中目标" : "实际应答"), direction:isRead(e) ? -1 : 1};
  }
  if (target && open && isInjected(e) && isRead(e)) return {tone:"fault", tag:"目标未应答"};
  if (target && !e.check && !isSwitch(e)) return {tone:"target", tag:"预期器件"};
  if (open) return {tone:"enabled", tag:target ? "目标 · 已选通" : "已选通"};
  return {tone:"off", tag:target ? "目标 · 断开" : "未选通"};
}
function drawCircuit(e) {
  const pair = focusedPair(e);
  $("subset").hidden = pair.length === branches.length;
  $("subset").textContent = "图示 " + pair.length + "/" + branches.length + " 颗";
  const small = phone.matches;
  const h = small ? 294 : 298;
  const cy = h/2;
  const diagram = svg("svg", {viewBox:"0 0 "+(small?350:860)+" "+h,
    role:"group", "aria-label":"当前事务的访问路径", class:small ? "compact" : "wide"});
  const bus = e.check ? "off" : fail(e) ? "fault" : "hit";
  const dir = e.check || !e.responders.length ? 0 : isRead(e) ? -1 : 1;
  const switchLabel = e.responders.includes(mux.ref) ? "开关应答" : "总线开关";
  const nodes = [];
  if (small) {
    diagram.append(cables(139,57,211,57,bus,dir), label(175,31,mcu.scl,"wire"),
      label(175,84,mcu.sda,"wire"));
    nodes.push(chip(mcu,72,57,134,100,"I²C 接口","cpu",true),
      chip(mux,278,57,134,100,switchLabel,"mux",true));
  } else {
    diagram.append(cables(204,cy,337,cy,bus,dir),
      label(270,cy-30,mcu.scl+" · SCL","wire"),
      label(270,cy+31,mcu.sda+" · SDA","wire"));
    nodes.push(chip(mcu,117,cy,174,114,"I²C 接口","cpu"),
      chip(mux,417,cy,160,134,switchLabel,"mux"));
  }
  pair.forEach((part,i) => {
    const {tone,tag,direction} = branchState(e,part);
    if (small) {
      const x = i ? 278 : 72;
      const g = svg("g", {class:"trace "+tone});
      for (const delta of [-7,7]) {
        const px = x+delta;
        g.append(path(i ? "M"+px+" 107 V187" :
          "M"+(237+delta)+" 107 V"+(130+delta)+" q0 8 -8 8 H"+(px+8)+" q-8 0 -8 8 V187"));
        if (direction) {
          const sign = delta < 0 ? 1 : direction;
          g.append(svg("path",{class:"arrow",d:"M"+(px-3)+" "+(166-sign*3)+" l3 "+(sign*4)+" l3 "+(-sign*4)}));
        }
      }
      diagram.append(g, label(x+34,166,channel(part.channel),"wire "+tone));
      nodes.push(chip(part,x,237,134,100,tag,tone,true));
    } else {
      const j = i-(pair.length-1)/2;
      const dest = cy+j*145;
      diagram.append(cables(497,cy+j*44,669,dest,tone,direction,589-Math.abs(j)*13),
        label(632,dest-30,channel(part.channel),"wire "+tone));
      nodes.push(chip(part,749,dest,160,106,tag,tone));
    }
  });
  diagram.append(...nodes);
  $("diagram").replaceChildren(diagram);

  const bits = el("div", "bits");
  for (let i=7; i>=0; --i) {
    const enabled = (e.mask>>i)&1;
    const bit = span(i, enabled ? "on" : "");
    bit.title = channel(i) + (enabled ? " 已选通" : " 断开");
    bits.append(bit);
  }
  const value = el("b", "mono", hex(e.mask));
  value.title = "事务前 " + hex(e.mask_before ?? e.mask) + "，事务后 " + hex(e.mask);
  const desc = span(route(e.mask),"mono");
  desc.title = desc.textContent;
  $("mask").replaceChildren(span(shortRef(mux.ref,5) + " 控制字"), value, bits, desc);
}
