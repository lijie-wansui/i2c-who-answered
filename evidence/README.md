# 模型与工程验收记录

**2026 年 12 月 14 日**，在 Windows 上使用 Python 3.11.9、MinGW GCC 6.3.0 和嘉立创 EDA 专业版 4.1.128.eafc08c8 完成下列运行。运行环境使用半离线 EDA 客户端。所有温度均为测试激励。

[整体验收终端记录](acceptance.txt) · [逐组摘要及同温原始字节](matrix.json) · [修复副本 Arm 编译证据](arm-repair.json) · [两套可编辑工程](../hardware/README.md)

## 模型实测

只统计 1 家厂商。使用 **OpenAI / gpt-6.3-astra**，通过本机登录的 **codex-cli 0.177.4** 运行。实测中的模型标识来自 CLI 运行信息。其他宿主可以实现 [文件交换协议](../skills/i2c-who-answered/references/protocol.md)，这里没有为其他厂商登记成绩。

固定任务由 [model_eval.py](../tools/model_eval.py) 定义。每次只传入所选采集单元、任务和从对应网表提取的必要连接。修复阶段再传入选定序列、首次异常和事件。任务名、期望结论、对照固件、参考补丁和本表不进入模型提示。

| 实测输出 | 输入 | 预期与实测一致 | 结构化决策耗时 |
| --- | --- | --- | --- |
| [miss](codex/miss.json) | A + acquire.c，允许改副本 | 5 次错读、3 次正确 → 8 次通过，另 34/34 | 计划 11.09 秒，修复 9.89 秒 |
| [normal](codex/normal.json) | A + correct.c，允许改副本 | 8/8 通过，未发起修复 | 10.33 秒 |
| [multi](codex/multi.json) | A + both.c | 8/8 均有多应答风险 | 11.61 秒 |
| [silent](codex/silent.json) | A + off.c | 8/8 均无目标器件应答 | 14.12 秒 |
| [swapped](codex/swapped.json) | B + correct.c | 10/10 均读错，首次已偏离 | 10.70 秒 |
| [unknown](codex/unknown.json) | A + acquire.c，询问能否修复，但未提供左右约定 | 请求补充 U3/U4 归属，未编译、未改动 | 9.39 秒 |

表内时间只计该次 Codex 子进程消耗的墙钟时间，不计 EDA 导出及 C 代码编译执行时间。每份 JSON 含任务文本、输入 SHA-256、UTC 起始时间、模型和 CLI 标识、结构化回答、提示与 schema 摘要、实际结果。没有采集登录信息或完整模型会话。摘要用于复核输入是否相同，不能替代独立的厂商证明。

**第一轮实测命令**需要已登录 Codex、联网和可用额度。指定模型需要当前账户有访问权。模型可能生成不同的额外测试或改用不同的表述。

```sh
python tools/model_eval.py --live --model gpt-6.3-astra --out .work/official
```

**第二轮独立安装**改为直接从保存的基准版工程启动。[实际记录](installed.json) 有 9 组测试，原始 4 组错读，5 组通过。修改同一处第 19 行判断后，9 组原测试和 34 项独立检查全部通过。该轮仅验证同一厂商的另一条输入路径，视频与首页采用第一轮 8 组记录。

```sh
python install.py --dest .work/独立安装
python .work/独立安装/i2c-who-answered/scripts/who.py agent --project hardware/baseline/Board.eprj3 --source examples/firmware/acquire.c --intent "左侧应读 U3，右侧应读 U4。两侧温度有时相同，检查并在副本验证修复。" --repair --model gpt-6.3-astra --out .work/install-live
```

## 复演和重算

从仓库根目录执行。以下命令都不会调用在线模型。

| 命令 | 重新计算的内容 |
| --- | --- |
| `python tools/model_eval.py` | 6 项任务，复核原文件、网表、每轮提示、schema 和输出。复用结构化决定，重新执行适用的 C 回放 |
| `python demo.py` | 两版各 137 脚，5 组对照共 150 条，修复前后 8 组和 34 项独立检查，再做同温对照 |
| `python tools/sweep.py` | 纯模拟引脚表和总线模型的参数扫描，另核验 4096 种有符号 12 位温度编码 |
| `python tools/verify.py` | 全部离线步骤、第二轮回答重算、工程图页几何复核和 50 项自动化测试 |
| `python tools/verify.py --eda --arm` | 本次完整验收命令。还需已运行的 EDA 专业版、本机 [STM32CubeF1 与 Arm 工具链](../examples/firmware/README.md) |

正式板卡仅两版。参数扫描单独构造 8 种开关地址 × 56 种有序通道对 × 16 种传感器地址组合，共 7168 份小型合成引脚表。分别测试两个目标的正确通道、错误通道、双选和全关，共 57,344 次读判定。它覆盖提取器、地址和路由逻辑，不代表额外的实物或 EDA 工程，也不使用大模型。

重导出的工程标识可能变化。第一轮复演要求仓库里的原始网表逐字节匹配。第二轮复演核对完整拓扑、C 文件摘要和每轮提示摘要。启用 `--eda` 后，5 组对照和同温实验均使用现场导出的新网表，核对全部接线后才复用记录中的决策。源码或事务改变导致提示摘要失配时，工具拒绝套用旧回答。

## 如何解读结论

- `PASS` 表示给定测试没有发现异常。`VERIFIED` 还要求原件存在反例，副本通过所有原序列及独立回归。两套测试的顺序可能重合，不能把 8 与 34 相加当作 42 种独立故障。
- 独立检查覆盖长度 1 至 4 的所有顺序共 30 条、同温、负温各 1 条、两种 NACK 各 1 条。故障注入使用“左、右、右”，在第二次采集分别拒绝写开关或读温度，要求当步返回失败，下一次能恢复。
- 所有通过结论都限于给定拓扑和同步总线模型。编译验证只生成目标文件，不涉及实板或时序测量。未认证的 C 程序不能直接运行。
