# 双测点温度采集原理图

向 TCA9548A 写入 `0x01`，发出 STOP，再访问 `0x48`。这次读到左侧还是右侧？

在 **A 版**，CH0 接左测点 U3。在 **B 版**，CH0 接右测点 U4。两版的传感器地址和选通字节都相同。用同一段 C 代码跑两次，观察应答器件是否跟随连线变化。这是本例要验证的问题。

| 版本 | CH0 · `0x01` | CH1 · `0x02` | 可编辑工程 | 原生图纸 | 原始网表 |
| --- | --- | --- | --- | --- | --- |
| A 基准 | U3 左 | U4 右 | [baseline](baseline/Board.eprj3) | [放大 A 版](baseline.png) | [baseline.enet](baseline.enet) |
| B 对调 | U4 右 | U3 左 | [swapped](swapped/Board.eprj3) | [放大 B 版](swapped.png) | [swapped.enet](swapped.enet) |

**打开工程请保留整个版本目录。** `Board.eprj3` 是索引，旁边的 `sch/Schematic1/` 包含图页和配置。每版一张 A3 原理图，预览由嘉立创 EDA 导出，分辨率 3300 × 2351。工程未制作 PCB，未打板或实测。

[![A 版原理图，左侧为 MCU，中间为总线开关，右上 CH0 接 U3，右下 CH1 接 U4](baseline.png)](baseline.png)

## 怎样读这张图

**测点和通道分开记录。** 本演示约定 U3 在左、U4 在右，告警分别返回 PA0 和 PA1。两版都遵照这个约定。图上的上下两行表示开关通道，不能按图页位置推断实物方位。真实项目的测点归属需要用户或工程记录确认。

| 端点 | A 版网络 | B 版网络 |
| --- | --- | --- |
| U3.1 · SCL | CH0_SCL | CH1_SCL |
| U3.6 · SDA | CH0_SDA | CH1_SDA |
| U4.1 · SCL | CH1_SCL | CH0_SCL |
| U4.6 · SDA | CH1_SDA | CH0_SDA |

另外 133 个引脚的网络归属不变。两版保留相同位号和元件型号。`ALERT_L`、`ALERT_R` 也保持原有对应关系。

- **上游**　U1 为 STM32F103C8T6。I2C1 使用 PB6 / SCL 和 PB7 / SDA，目标速率 100 kHz。图中与下文均使用 7 位地址。[ST 数据手册](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf)
- **开关**　U2 的 A2、A1、A0 均接地，地址为 `0x70`。R3 将低有效 RESET 上拉。控制字在 STOP 后生效，`0x00` 断开所有支路，`0x03` 同时接通 CH0 和 CH1。后者会让两颗同址器件同时可达，单看 ACK 无法确认来源。[TI TCA9548A 手册](https://www.ti.com/lit/ds/symlink/tca9548a.pdf)
- **测温**　U3 和 U4 均为 TMP102AIDRLR，ADD0 均接地，地址均为 `0x48`。R11、R12 分别上拉两个独立的告警输出。C10、C11 各为 10 nF，分别服务 CH0 和 CH1 上的传感器。[TI TMP102 手册](https://www.ti.com/lit/ds/symlink/tmp102.pdf)

### 电源、启动与调试

| 功能 | 连接 |
| --- | --- |
| 外接稳压电源 | J1 从 1 脚起依次为 3.3 V、GND。C1 为 10 µF 储能电容 |
| 主控电源 | C2–C4 分别用于三组 VDD，C5 用于直接接 3.3 V 的 VBAT，均为 100 nF。C6、C7 在 VDDA 上并联 100 nF 与 1 µF |
| 启动与复位 | 使用内部 HSI 时钟。R8、R9 各 10 kΩ 下拉 BOOT0、PB2/BOOT1。R10 与 C8 构成 NRST 的 10 kΩ 上拉和 100 nF 对地电容 |
| 调试 | J2 从 1 脚起依次为目标电压参考、SWDIO、SWCLK、NRST、GND。使用本图自定义的五针顺序 |
| 总线 | R1、R2 对应上游，R4、R5 对应 CH0，R6、R7 对应 CH1。每段 SDA 和 SCL 各有 4.7 kΩ 上拉。C9 为 U2 的 100 nF 去耦 |

图下方集中绘制主控电容，方便核对电源域。实际布板应按 [ST AN2586](https://www.st.com/resource/en/application_note/an2586-stm32-hardware-design-guidelines-stmicroelectronics.pdf) 靠近对应的供电引脚布置。若两路同时接通，单根线上的三只上拉在理想导通条件下约为 1.57 kΩ，按 3.3 V 估算的低电平电流约 2.1 mA。布板前仍需核对器件公差、导通电阻、总线电容、上升时间和去耦回路。

## 核验两份工程

在仓库根目录运行以下命令。离线核验只需 Python 3.10 及以上版本的标准库。

```sh
python hardware/design/crosscheck.py
python hardware/design/test_crosscheck.py -v
python skills/i2c-who-answered/scripts/who.py inspect --netlist hardware/baseline.enet
python skills/i2c-who-answered/scripts/who.py inspect --netlist hardware/swapped.enet
```

[contract.py](design/contract.py) 将制造网表与逐脚设计要求比较，检查位号、制造商型号、立创编号和每个引脚的网络。[crosscheck.py](design/crosscheck.py) 还从工程索引追踪到图页，按符号内引脚坐标、镜像与旋转还原端点，沿正交线段核对网络和显式未连接标记。它只覆盖本例的单页、整数网格、无交叉布线。Skill 读取的是嘉立创 EDA 正式导出的网表。

本次两版分别验证了 **29 个器件、137 个引脚、16 个有名网络、42 个显式未连接标记**。原理图 DRC 均返回 0 项。对 `.esch2` 与 `.ecfg` 单独运行 `format validate` 各有 1 条跨文件引用信息 `REF_UNVERIFIABLE`，错误和警告均为 0。离线脚本另行核对图页、原理图和板卡之间的引用。

[回归测试](design/test_crosscheck.py) 对两份原件做正向检查，再在临时副本逐一模拟六种异常。移走 U3、断开上游 SDA、删除未连接标记、引入斜线、换错索引、换错网表均应被拦截。测试共 7 项，原件保持只读。

### 用官方 CLI 重新导出

启动[嘉立创 EDA 专业版客户端](https://prodocs.lceda.cn/cn/api/guide/cli.html)，选用支持本地工程的模式。可通过 `LCEDA_CLI` 指定可执行文件。以下命令在临时副本上读取工程，目标网表路径须未被占用。

```sh
python skills/i2c-who-answered/scripts/who.py export --project hardware/baseline/Board.eprj3 --dest .work/recheck/baseline.enet
python skills/i2c-who-answered/scripts/who.py export --project hardware/swapped/Board.eprj3 --dest .work/recheck/swapped.enet
python hardware/design/contract.py .work/recheck
```

### 从空工程重建

本次使用 Windows 版嘉立创 EDA 专业版 `4.1.128.eafc08c8` 和 Python 3.11。完整重建需要半离线模式、可用的系统器件库和一个尚未创建的输出目录。

```sh
python hardware/design/build.py .work/new-boards
python hardware/design/crosscheck.py .work/new-boards
```

[build.py](design/build.py) 用独立的无头会话新建本地工程。[draw.js](design/draw.js) 按型号与立创编号查找器件，核对引脚、放置、走线和标注。脚本关闭临时工程后去掉空白 PCB 和拼板占位，补齐画布及文字、折线的显示默认值。工程的 `owner`、文档头的 `user` 均置空，`client` 改用按项目生成的替代标识。

随后脚本重新打开整理后的工程，通过 `sch_ManufactureData.getNetlistFile` 以 `JLCEDA` 格式导出。随工程交付的 `.enet` 保留原始返回文本，未改写或手工脱敏。重新创建工程或从副本导出时，项目标识、库标识与时间信息可能变化。复现时以器件与逐脚连接为准。
