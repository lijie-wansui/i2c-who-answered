// Executed by the desktop EDA CLI in a NEW, empty .eprj3 sheet.
// All coordinates are in 10 mil units, positive Y up. Individual pins are
// checked against the current library before any wires are created.
async function draw(eda, spec) {
  const part = eda.sch_PrimitiveComponent;
  const attr = eda.sch_PrimitiveAttribute;
  const check = (value, what) => {
    if (!value) throw new Error(what);
    return value;
  };
  const sheet = await eda.dmt_Schematic.getCurrentSchematicPageInfo();
  const project = await eda.dmt_Project.getCurrentProjectInfo();
  const doc = {
    projectId: project.uuid,
    schematicName: project.data[0].schematic.name,
    pageName: sheet.name,
  };
  const existing = await part.getAll("part");
  check(Array.isArray(existing) && !existing.length, "expected empty schematic");
  const item = value => ({value, showTitle: false, showValue: false});
  const swap = spec.variant === "swapped";
  const rev = swap ? "B" : "A";
  const temp = swap ? ["U4", "U3"] : ["U3", "U4"];
  const sensorName = id => id === "U3" ? "左测点" : "右测点";
  const components = spec.components;
  check(await eda.dmt_Schematic.modifySchematicPageTitleBlock(true, {
    Size: item("A3"), "Page Size": item("A3"), "Title Block": item("0"),
    Version: item(rev), Company: item("I2C Who Answered"),
  }), "sheet setup");
  const ink = "#102D47", muted = "#415D74", blue = "#13568B";
  const zero = "#006A62", one = "#974111", line = "#809AAC";
  const heading = swap ? one : zero;
  const parts = {};
  const pins = {};
  const devices = new Map();
  const flags = [];
  const labels = [];
  const nc = [];
  const degree = rotation => ((rotation % 360) + 360) % 360;

  async function place(ref, x, y, angle = 0, mirror = false) {
    const {manufacturer_part: model, lcsc} = components[ref].identity;
    if (!devices.has(model)) {
      const list = await eda.lib_Device.search(model);
      const device = list?.find(it => it.name === model && it.supplierId === lcsc);
      check(device, "missing library component " + model + " / " + lcsc);
      devices.set(model, {libraryType: "3", uuid: device.uuid, libraryUuid: device.libraryUuid});
    }
    const p = await part.create(devices.get(model), x, y, undefined, angle, mirror, true, true);
    const id = check(p?.getState_PrimitiveId(), "place " + ref);
    const original = await part.get(id);
    const properties = original.getState_OtherProperty();
    check(await part.modify(id, {designator: ref, otherProperty: properties}), "assign " + ref);
    const source = await part.get(id);
    check(source.manufacturerId === model && source.supplierId === lcsc, "unexpected MPN on " + ref);
    parts[ref] = id;
    const pinList = await part.getAllPinsByPrimitiveId(id);
    check(pinList.length === Object.keys(components[ref].pins).length, "pin count on " + ref);
    for (const pin of pinList) {
      const name = ref + "." + pin.pinNumber;
      check(!pins[name], "duplicate " + name);
      pins[name] = {x: pin.x, y: pin.y, side: degree(pin.rotation)};
      if (components[ref].intentional_nc_pins.includes(pin.pinNumber)) {
        nc.push({primitiveId: id, pinId: pin.primitiveId, noConnect: true});
      }
    }
    // Make both the reference and the value legible at whole-sheet scale.
    for (const a of await attr.getAll(id)) {
      if (!a.valueVisible || !["Designator", "Name"].includes(a.key)) continue;
      const isRef = a.key === "Designator";
      const size = ref.startsWith("U") ? (isRef ? 13 : 11) : 10;
      const format = {fontSize: size, bold: isRef, color: isRef ? ink : blue};
      if (ref.startsWith("U")) format.y = a.y + (isRef ? 8 : -7);
      if (ref.startsWith("J")) {
        if (!isRef) format.x = x - 12;
        format.y = a.y + (isRef ? 5 : -7);
      }
      check(await attr.modify(a.primitiveId, format), "attribute " + ref);
    }
  }

  await place("U1", 255, 735);
  await place("U2", 740, 755, 0, true);
  // Keep the component creation order stable, including the exported
  // designator-to-Unique-ID mapping, when exchanging the two channels.
  await place("U3", 1330, swap ? 500 : 800);
  await place("U4", 1330, swap ? 800 : 500);
  await place("J1", 170, 215);
  await place("J2", 920, 210);
  const passives = [
    ["R1", 490, 870], ["R2", 530, 720, 180], ["R3", 910, 870],
    ["R4", 1480, 960], ["R5", 1110, 850],
    ["R6", 1480, 660], ["R7", 1110, 550],
    ["R8", 100, 440], ["R9", 210, 440], ["R10", 340, 480],
    ["R11", 520, 450], ["R12", 630, 450],
    ["C8", 420, 410], ["C9", 800, 890],
    ["C10", 1530, 760], ["C11", 1530, 460],
  ];
  for (let i = 0; i < 7; i++) passives.push(["C" + (i + 1), 270 + i * 70, 210]);
  for (const [ref, x, y, angle = 90] of passives) await place(ref, x, y, angle);

  function terminal(key, net) {
    const [ref, pin] = key.split(".");
    check(components[ref].pins[pin] === net, "unexpected net for " + key + " on " + net);
    const p = check(pins[key], "pin missing " + key);
    return [p.x, p.y];
  }
  async function route(net, points, label = null) {
    const path = points.flatMap(pt => typeof pt === "string" ? terminal(pt, net) : pt);
    for (let i = 0; i < path.length; i += 2) {
      check(!(path[i] % 10 || path[i + 1] % 10), "off grid " + path);
      if (!i) continue;
      check((path[i] === path[i - 2]) !== (path[i + 1] === path[i - 1]),
            "degenerate or diagonal " + path);
    }
    // Only explicitly named routes receive a label. Wire branches derive
    // their net from the T-junction or the connected supply symbol.
    const wire = await eda.sch_PrimitiveWire.create(path, label ? net : undefined);
    const id = check(wire?.getState_PrimitiveId(), "wire " + net + " " + path);
    if (label) labels.push({net, id, label});
  }
  const power = "+3V3", ground = "GND";
  async function rail(net, x, y) {
    const flag = await part.createNetFlag(net === ground ? "Ground" : "Power", net, x, y, 0, false);
    flags.push(check(flag?.getState_PrimitiveId(), "power symbol"));
  }
  async function supply(net, endpoint, ...xy) {
    const p = xy.at(-1);
    await rail(net, p[0], p[1]);
    await route(net, [endpoint, ...xy]);
  }
  async function stub(key, length = 80) {
    const [ref, pin] = key.split(".");
    const net = components[ref].pins[pin];
    const {x, y, side} = pins[key];
    check([0, 180].includes(side), "stub orientation " + key);
    const end = x + (side === 0 ? length : -length);
    await route(net, [key, [end, y]], [(x + end) / 2, y]);
  }

  // I2C1. The two pull-ups join opposite sides of the pair without crossing.
  await route("I2C1_SDA", ["U1.43", "U2.23"], [565, 800]);
  await route("I2C1_SCL", ["U1.42", "U2.22"], [565, 790]);
  await route("I2C1_SDA", ["R1.2", [490, 800]]);
  await supply(power, "R1.1", [490, 920]);
  await route("I2C1_SCL", ["R2.2", [470, 720], [470, 790]]);
  await supply(power, "R2.1", [590, 720], [590, 740]);

  // Both IC supply pins at the top go directly to power flags. Dense
  // groups below are on short local stubs with native net name attributes.
  await supply(power, "U1.1", [100, 850], [100, 890]);
  await supply(power, "U1.48", [390, 850], [390, 890]);
  for (const n of [7, 8, 9, 10, 11, 20, 23, 24, 34, 35, 36, 37, 44, 47]) {
    await stub("U1." + n);
  }

  // Switch. A0, A1, A2 are tied low. The active-low reset is pulled high.
  await supply(power, "U2.24", [650, 810], [650, 930]);
  await route(power, ["C9.1", [650, 910]]);
  await supply(ground, "C9.2", [800, 850]);
  await supply(ground, "U2.12", [830, 700], [830, 670]);
  await supply(ground, "U2.21", [650, 780], [650, 740]);
  await route(ground, ["U2.1", [870, 810]], [847, 810]);
  await route(ground, ["U2.2", [820, 800], [820, 810]]);
  await route("MUX_RST_N", ["U2.3", [910, 790], "R3.2"], [858, 790]);
  await supply(power, "R3.1", [910, 920]);

  // Two identical channel layouts, including separate SDA and SCL pull-ups.
  // Only the sensors move on revision B. ALERT follows the sensor identity.
  for (let ch = 0; ch < 2; ch++) {
    const y = 800 - ch * 300, sensor = temp[ch];
    const xa = ch ? 1000 : 980, xb = ch ? 980 : 1000;
    const sda = "CH" + ch + "_SDA", scl = "CH" + ch + "_SCL";
    const dataPin = "U2." + (4 + 2 * ch), clkPin = "U2." + (5 + 2 * ch);
    const pullA = ch ? "R6" : "R4", pullB = ch ? "R7" : "R5";
    const cap = ch ? "C11" : "C10";
    await route(sda, [dataPin, [xa, pins[dataPin].y], [xa, y + 120],
                      [1480, y + 120], [1480, y + 10], sensor + ".6"], [1320, y + 120]);
    await route(scl, [clkPin, [xb, pins[clkPin].y], [xb, y + 10], sensor + ".1"],
                [1195, y + 10]);
    await route(sda, [pullA + ".2", [1480, y + 120]]);
    await supply(power, pullA + ".1", [1480, y + 190]);
    await route(scl, [pullB + ".2", [1110, y + 10]]);
    await supply(power, pullB + ".1", [1110, y + 80]);
    await stub(sensor + ".2", 80);
    await stub(sensor + ".3", 120);
    await supply(power, sensor + ".5", [1530, y], [1530, y + 50]);
    await route(power, [cap + ".1", [1530, y]]);
    await supply(ground, sensor + ".4", [1430, y - 10], [1430, y - 90]);
    await route(ground, [cap + ".2", [1530, y - 80], [1430, y - 80]]);
  }

  // Boot, reset and two independent active-low alert returns.
  for (const [ref, x, net] of [["R8", 100, "BOOT0"], ["R9", 210, "BOOT1"]]) {
    await route(net, [ref + ".1", [x, 490], [x + 60, 490]], [x + 32, 490]);
    await supply(ground, ref + ".2", [x, 390]);
  }
  await supply(power, "R10.1", [340, 510]);
  await route("NRST", ["R10.2", [340, 440], [420, 440], "C8.1"], [384, 440]);
  await supply(ground, "C8.2", [420, 380]);
  for (const [ref, x, net] of [["R11", 520, "ALERT_L"], ["R12", 630, "ALERT_R"]]) {
    await supply(power, ref + ".1", [x, 500]);
    await route(net, [ref + ".2", [x, 400], [x + 70, 400]], [x + 37, 400]);
  }

  // External regulated supply and the MCU's bulk, digital and analog bypass.
  await supply(power, "J1.1", [80, 220], [80, 260]);
  await supply(ground, "J1.2", [80, 210], [80, 160]);
  await supply(power, [690, 250], [270, 250], [270, 270]);
  await supply(ground, [690, 170], [270, 170], [270, 150]);
  for (let i = 0; i < 7; i++) {
    const x = 270 + i * 70;
    await route(power, ["C" + (i + 1) + ".1", [x, 250]]);
    await route(ground, ["C" + (i + 1) + ".2", [x, 170]]);
  }
  await supply(power, "J2.1", [800, 230], [800, 260]);
  await supply(ground, "J2.5", [800, 190], [800, 160]);
  for (const n of [2, 3, 4]) await stub("J2." + n);

  // Anchor labels on a verified horizontal segment. Do this after T joins,
  // which may reassign the host wire's identifier.
  for (const {net, id, label: [x, y]} of labels) {
    const attrs = await attr.getAll(id);
    const a = attrs.find(it => ["Name", "NET"].includes(it.key) && it.value === net);
    check(a, "missing label " + net + " at " + x + "," + y);
    const color = net.startsWith("CH0") ? zero : net.startsWith("CH1") ? one : blue;
    check(await attr.modify(a.primitiveId, {
      x, y, color, rotation: 0, alignMode: 6, fontSize: net.startsWith("CH") ? 12 : 10,
    }), "label " + net);
  }

  await annotate(eda, {ink, muted, blue, zero, one, line, heading, rev, swap, temp, sensorName});
  check(await eda.sch_Document.save(), "save");
  check((await eda.sch_Document.waitForAllDocsConsistent()).ok, "wait before NC");
  for (const entry of nc) {
    const result = await eda.sch_SourcePin.setNoConnect({...doc, ...entry});
    check(result.ok, "NC " + entry.pinId);
  }
  check((await eda.sch_Document.waitForAllDocsConsistent()).ok, "wait after NC");
  return {parts: Object.keys(parts).length, flags: flags.length, nc: nc.length};
}

async function annotate(eda, {ink, muted, blue, zero, one, line, heading, rev, swap, temp, sensorName}) {
  async function text(x, y, value, size = 14, color = muted, bold = false, align = 2) {
    const t = await eda.sch_PrimitiveText.create(x, y, value, 0, color, "Microsoft YaHei",
                                                 size, bold, false, false, align);
    if (!t) throw new Error("text " + value);
  }
  async function rule(x1, x2, y, color = line, width = 1) {
    const l = await eda.sch_PrimitivePolygon.create([x1, y, x2, y], color, "none", width);
    if (!l) throw new Error("rule");
  }
  async function section(x, y, index, title, color = ink) {
    await text(x, y, index, 19, color, true);
    await text(x + 45, y, title, 19, color, true);
  }

  await text(60, 1100, "谁在应答？", 34, ink, true);
  await text(250, 1100, "I²C  双测点温度采集板", 26, ink, true);
  await text(1000, 1100, "3.3 V    /    100 kHz    /    7-bit", 17, muted, true);
  await text(1590, 1100, swap ? "B    通道对调" : "A    基准连接", 25, heading, true, 8);
  await rule(60, 1590, 1060, heading, 2);
  await section(60, 1010, "01", "主控与上游总线");
  await text(60, 972, "STM32F103C8T6    ·    内部 HSI 时钟", 15);
  await text(60, 945, "I2C1    /    PB6  时钟    /    PB7  数据", 15);
  await section(610, 1010, "02", "八通道开关");
  await text(610, 975, "TCA9548A    ·    A2 A1 A0 = 000    ·    0x70", 15);
  for (let i = 0; i < 2; i++) {
    const y = 1010 - i * 300;
    const name = sensorName(temp[i]);
    const c = i ? one : zero;
    await text(1050, y, "CH" + i, 19, c, true);
    await text(1120, y, temp[i] + "    " + name + "    /    TMP102    /    0x48", 19, c, true);
    await text(1050, y - 38, "选通字节   " + (i ? "0x02" : "0x01") + "     ·     ADD0 接地", 15);
  }
  await section(60, 560, "03", "启动与复位");
  await section(490, 560, "04", "告警上拉");
  await section(745, 560, "05", "开关状态");
  await text(747, 500, "0x00    全部断开", 15);
  await text(747, 460, "0x03    两路同时接通", 15);
  await text(747, 420, "同址应答时，ACK 不能区分来源。", 14, one);
  await rule(60, 1590, 350);
  await section(60, 313, "06", "供电与主控去耦");
  await section(760, 313, "07", "SWD 调试");
  await section(1050, 313, "08", "测点对应关系");
  await text(60, 117, "J1 输入稳压 3.3 V", 14, ink);
  await text(255, 117, "C1 储能     C2–C4 数字电源     C5 备用电源     C6、C7 模拟电源", 13);
  await text(758, 117, "J2.1 为目标电压参考", 14);
  for (const [x, title] of [[1050, "测点"], [1180, "位号"], [1300, "通道"], [1430, "告警输入"]]) {
    await text(x, 251, title, 14, muted, true);
  }
  await rule(1050, 1590, 229);
  for (const i of [0, 1]) {
    const y = 193 - 53 * i;
    const n = i === 0 ? "U3" : "U4";
    const ch = temp.indexOf(n);
    for (const [x, value] of [[1050, sensorName(n)], [1180, n], [1300, "CH" + ch],
                              [1430, i ? "PA1  /  ALERT_R" : "PA0  /  ALERT_L"]]) {
      await text(x, y, value, 16, ch ? one : zero, true);
    }
  }
  await rule(60, 1590, 83, heading, 2);
  await text(60, 52, "I2C WHO ANSWERED     /     STM32  +  TCA9548A  +  2 × TMP102", 15, ink, true);
  await text(1590, 52, "SCHEMATIC     /     REV " + rev + "     /     1 OF 1", 15, ink, true, 8);
}
