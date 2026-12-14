# 谁在应答？I2C 同地址器件错读诊断与修复 Skill

**把两个模拟测点都设成 25 ℃，先读左，再读右。两次都返回 `HAL_OK` 和字节 `19 00`。右边真的被读过吗？**

在这块双测点采集板上，答案是没有。左侧编号为 0，固件把这个合法的缓存值当成了假，跳过切换。第二次访问同一地址时，仍然是左侧的 U3 在应答。

[▶ 观看 2 分 23 秒演示](https://lijie-wansui.github.io/i2c-who-answered/video.html)　·　[交互回放](https://lijie-wansui.github.io/i2c-who-answered/)　·　[下载 Skill 与离线报告](https://github.com/lijie-wansui/i2c-who-answered/releases/latest)　·　[实测记录](evidence/README.md)

[![实际运行生成的交互报告。右侧目标 U4，选通状态仍为 0x01，U3 返回成功](docs/replay.png)](https://lijie-wansui.github.io/i2c-who-answered/repair/report.html)

> 在[同温实验](https://lijie-wansui.github.io/i2c-who-answered/equal/report.html)点“修复后”。地址、状态和温度字节保持一致，第二次读取的来源从 U3 变为 U4。图中温度是测试输入，所有回放均为软件模拟。

AI Agent 赛道 · 2026-12-14 立项 · #嘉立创EDA AI生态热身赛

## 快速复现

**只看效果**可以直接打开上面的交互回放，或下载 [离线回放包](https://github.com/lijie-wansui/i2c-who-answered/releases/download/v1.0.0/i2c-who-answered-replay.zip)，解压后双击 `replay/index.html`。报告可以逐笔播放、回看上次选通、定位异常行、查看补丁和下载 JSON。

**自己运行**需要 Python 3.10+、主机 GCC 和可信 C 源码。无需安装 Python 第三方包。以下命令在仓库根目录执行，Windows 也可以双击 [run-demo.cmd](run-demo.cmd)。

```sh
git clone https://github.com/lijie-wansui/i2c-who-answered.git
cd i2c-who-answered
python --version
gcc --version
python demo.py --open
```

`demo.py` 使用仓库中的嘉立创网表，重新编译运行固件，用已记录的模型决策生成修复副本。它不会联网调用模型。首次输出为 `out/demo/index.html`，已有目录时自动使用新名称。无桌面环境时去掉 `--open`。

### 预期输出

```text
EDA  137 pins per board  /  4 changed pins
missed    30 / 30  WRONG_DEVICE=16, PASS=14
normal    30 / 30  PASS=30
both      30 / 30  MULTIPLE=30
off       30 / 30  NO_ACK=30
swapped   30 / 30  WRONG_DEVICE=30
REPLAY   VERIFIED | original tests 8 | extra 34/34
EQUAL    25 C / 25 C  |  identical bytes, status and address  |  U3+U3 -> U3+U4
```

这里的 `30 / 30` 表示 30 条序列**逐条符合预期**。故障用例必须在预期的顺序中报错。所有用例及实际结果见 [matrix.json](evidence/matrix.json)。

## 安装和调用 Agent Skill

[技能入口](skills/i2c-who-answered/SKILL.md) 包含分析、提问、决策和验收流程。安装脚本仅复制该技能目录，校验文件并测试入口。默认位置为 `$CODEX_HOME/skills` 或用户目录下的 `.codex/skills`，已有不同版本时会停止。

```sh
python install.py
```

也可用 `python install.py --dest ./out/skills` 安装到指定的技能父目录，或从[独立压缩包](https://github.com/lijie-wansui/i2c-who-answered/releases/download/v1.0.0/i2c-who-answered-skill.zip)提取 `i2c-who-answered` 目录。刷新宿主的技能列表或新开会话，在仓库目录给出这样的任务。

> 使用 $i2c-who-answered。检查 hardware/baseline.enet 和 examples/firmware/acquire.c。左侧应读 U3，右侧应读 U4。单读正常，先左后右偶尔得到相同温度。允许在本机编译这个示例，在副本验证最小修复，告诉我第一次错读发生在哪一行。

宿主可通过 [本地文件协议](skills/i2c-who-answered/references/protocol.md) 自行完成两轮结构化决策。也可在明确允许发送所选代码和精简连线给 Codex 后，直接运行下列命令。要求本机已登录 Codex CLI，可能消耗账户额度。

```sh
python skills/i2c-who-answered/scripts/who.py agent --netlist hardware/baseline.enet --source examples/firmware/acquire.c --intent "左侧应读 U3，右侧应读 U4。两侧温度有时相同，检查并在副本验证修复。" --repair --out out/agent
```

本次 **OpenAI Codex / gpt-6.3-astra** 实测覆盖 [6 项任务](evidence/README.md)。首轮模型提出 8 组采样顺序，发现 5 组错读。单行修改后，原 8 组及 34 项独立检查全部通过。单独安装后直接用工程重跑，另一次生成了 9 组，结论一致。其他宿主仅提供接口，未计入实测厂商。

## 从工程现场导出

1. 打开嘉立创 EDA 专业版桌面客户端。本项目用半离线模式和匹配版本的 [官方 CLI](https://prodocs.lceda.cn/cn/api/guide/cli.html) 验证。Windows 自动查找安装位置，也可用 `--cli "可执行文件路径"` 或环境变量 `LCEDA_CLI`。
2. 保留 [A 版](hardware/baseline) 和 [B 版](hardware/swapped) 的完整目录。脚本将已保存的工程索引及相邻的原理图复制到临时目录，打开独立会话，等待图页就绪，通过 `sch_ManufactureData.getNetlistFile` 获取 JLCEDA 格式网表。
3. 运行以下命令。第一条只检查拓扑，第二条对两版工程各导出一次并重新运行对照实验。

```sh
python skills/i2c-who-answered/scripts/who.py inspect --project hardware/baseline/Board.eprj3
python demo.py --eda --open
```

两版图纸中，U3 始终定义为左侧、U4 为右侧。B 版只交换它们的 SCL 和 SDA，位号、地址和固件均不变。基准版 `correct.c` 的 30 条全部正确，换板后同一文件的 30 条全部错读。[放大图纸、逐脚核对和从空工程重建](hardware/README.md)。

## 单独运行测试

以下示例不调用模型。前三条按相同的用户约定运行三份固件，第四条固定左右同温并验证人工对照副本。每次查看命令打印的 `report.html`。

```sh
python skills/i2c-who-answered/scripts/who.py check --netlist hardware/baseline.enet --source examples/firmware/correct.c --entry read_temperature --targets U3 U4 --out out/ok
python skills/i2c-who-answered/scripts/who.py check --netlist hardware/baseline.enet --source examples/firmware/both.c --entry read_temperature --targets U3 U4 --out out/both
python skills/i2c-who-answered/scripts/who.py check --netlist hardware/baseline.enet --source examples/firmware/off.c --entry read_temperature --targets U3 U4 --out out/off
python skills/i2c-who-answered/scripts/who.py check --netlist hardware/baseline.enet --source examples/firmware/acquire.c --entry read_temperature --targets U3 U4 --raw 400 400 --candidate examples/firmware/correct.c --out out/equal
```

| 输出目录 | 预期结论 | 要核对的内容 |
| --- | --- | --- |
| `ok` | `PASS` | 正确轮询，默认 6 组通过 |
| `both` | `MULTIPLE` | 两个 0x48 器件同时可见，即使 HAL 返回成功也不能归属 |
| `off` | `NO_ACK` | 选通写入成功，后续读请求无人应答 |
| `equal` | `VERIFIED` | 原始 6 组中 2 组错读，同温下仍能复现。候选 6/6，额外 34/34 |

退出码 0 表示通过或已验证，1 表示检出问题或候选未通过，2 表示输入或工具错误，3 表示等待决策或澄清。故障用例返回 1 正是诊断预期。需要所有验收项一起运行时用 `python tools/verify.py`，有完整 EDA 与 Arm 环境时可加 `--eda --arm`。

## 目标验收表

| 立项目标 | 可复查的结果 | 证据 |
| --- | --- | --- |
| 接入嘉立创 EDA 工程 | 两个可编辑 .eprj3，各 29 器件、137 引脚、16 个网络，独立复核图页连线 | [工程](hardware) · [核验程序](hardware/design/crosscheck.py) |
| 模型定位入口并设计测试 | 选出 read_temperature，包含两个方向的单读、交替、连续读取 | [计划及补丁原文](evidence/codex/miss.json) |
| 定位同地址错读 | 第 27 行右读仍经 U2 CH0 到达 U3。根因在第 19 行，缓存 0 导致漏掉第 21 行选通 | [原代码](examples/firmware/acquire.c#L19-L28) · [逐笔回放](https://lijie-wansui.github.io/i2c-who-answered/repair/report.html) |
| 正常、多应答、无应答 | 逐条运行 C 代码，结果符合独立预期 | [五组对照](evidence/matrix.json) |
| 最小修复与回归 | 只比较缓存和目标侧。重新编译副本，验证原测试、同温、负温、选通与读失败恢复 | [核验日志](evidence/acceptance.txt) · [Arm 编译](evidence/arm-repair.json) |
| 更换连线后结论改变 | 相同固件，只有 4 个物理端点换网，首次读取即错 | [B 版回放](https://lijie-wansui.github.io/i2c-who-answered/swapped/report.html) |
| 对应关系缺失时暂停 | 请求明确左右位号，未执行采集程序或修改代码 | [澄清记录](evidence/codex/unknown.json) |

## 如何判断谁在应答

模型读意图和代码，设计采样顺序并解释反例。[拓扑提取器](skills/i2c-who-answered/scripts/whoanswered/topology.py) 按 SDA、SCL 成对匹配通道，根据器件地址脚还原地址。左右归属始终来自用户约定。

[原生执行器](skills/i2c-who-answered/scripts/whoanswered/runner.py) 在电脑上编译可信 C 文件。每组重新启动进程，同一组内保留静态变量。[模拟 HAL](skills/i2c-who-answered/assets/hal/replay.c) 把实际调用、参数和源码行交给 [总线模型](skills/i2c-who-answered/scripts/whoanswered/bus.py)，等返回后 C 代码再往下执行。引擎按照开关掩码和地址计算可见的应答者，再与用户期望比较，温度解码也要一致。

- 开关每个控制位对应一个支路。选通写入完成后更新状态，失败时保持旧状态。[TI TCA9548A 数据手册](https://www.ti.com/lit/ds/symlink/tca9548a.pdf)
- TMP102 普通模式使用有符号 12 位采样，单位 1/16 ℃。本例两颗 ADD0 都接地，七位地址都是 0x48。[TI TMP102 数据手册](https://www.ti.com/lit/ds/symlink/tmp102.pdf)
- STM32 HAL 的设备地址参数按七位地址左移一位传入，因此日志中的 0x90 和总线地址 0x48 对应同一器件地址。[ST 官方 HAL I2C 驱动](https://github.com/STMicroelectronics/stm32f1xx-hal-driver/blob/master/Src/stm32f1xx_hal_i2c.c)

## 支持范围和安全

针对单个 STM32、一个 TCA9548A、至少两个 TMP102，重点验证 STM32F103 的 I2C1 和阻塞式 HAL 调用。使用单文件采集入口，地址脚应有明确的直接连线。当前模型假定开关复位已释放，未建模其他总线设备。需要在函数内部重试、使用中断或 DMA、不同器件协议时，先核对 [接口约定及限制](skills/i2c-who-answered/references/protocol.md)。

**只运行可信 C 文件。** 执行器会生成并运行本机程序，超时和表达式限制无法隔离不可信代码。只有 `VERIFIED` 才产生 `verified/` 下的修复副本和差异。原始工程与 C 文件保持不变。报告含源码，转发前请复核内容。

本项目交付原理图和软件验证工具。未制作 PCB，未烧录或测量实板。电气性能、物理时序和真实器件响应需另行验证。[MIT 许可](LICENSE) · [第三方资源及开发说明](NOTICE.md)。
