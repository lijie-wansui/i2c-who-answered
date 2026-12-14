# 一段采集代码，两种验证

左侧探头在通道 0，右侧在通道 1。单独读右侧没问题，为什么先读左侧，再读右侧，就会拿到左侧的数据？

四个文件是独立的 STM32 HAL 采集模块。每次只编译其中一个。主机回放负责检查访问顺序，另有可选的 Arm 交叉编译用来核对 ST 官方接口。两个步骤都不要求连接硬件。

## 先看一条失败轨迹

对基准接线，左侧为 U3，右侧为 U4。运行 [acquire.c](acquire.c) 时，假设两次读操作都收到应答。

| 动作 | 缓存值 | 发出的操作 | 实际可见器件 |
| --- | --- | --- | --- |
| 首次读左 | −1 → 0 | 向开关写 0x01，然后读温度寄存器 | U3 |
| 紧接着读右 | 0 → 0 | 只读温度寄存器 | **U3，预期 U4** |
| 另起进程，首次读右 | −1 → 1 | 向开关写 0x02，然后读温度寄存器 | U4 |

原因在 `if (cached_side && cached_side != side)`。通道号 0 在布尔条件中是假值，导致读左之后再也不会写开关。第二次读调用仍可以返回 `HAL_OK`。即便两侧温度恰好相等，来源错误依然存在。

| 文件 | 目的 | 预期结果 |
| --- | --- | --- |
| [acquire.c](acquire.c) | 缓存条件丢失有效的 0 号通道 | 左→右时错读 |
| [correct.c](correct.c) | 只在缓存值变化时选通，作为独立对照 | 正确轮询，再次访问同一侧可省略选通 |
| [both.c](both.c) | 写 0x03，同时打开两路 | 同地址器件可能一起应答，数据不可信 |
| [off.c](off.c) | 写 0x00，关闭全部支路 | 开关写入成功，随后温度读取无应答 |

`correct.c` 只用于对照。修复是否通过要看候选补丁的再次执行结果。

## 对接自己的采集函数

```c
#include "stm32f1xx_hal.h"
extern I2C_HandleTypeDef hi2c1;
HAL_StatusTypeDef read_temperature(int side, int16_t *raw);
```

- 传入单个自包含的 C11 文件，入口名可变。保留上述签名，`side` 为 0 或 1。仅在 `HAL_OK` 时读取输出，单位为 1/16 °C。不要定义 `main` 或依赖工程私有头文件。
- 目前模拟一条 `hi2c1` 总线上的阻塞调用，覆盖 `HAL_I2C_Master_Transmit`、`HAL_I2C_Master_Receive`、`HAL_I2C_Mem_Read`、`HAL_I2C_Mem_Write`。采集模块使用移位后的地址参数 0xE0 和 0x90。详情见 [ST 的 F1 I2C HAL](https://github.com/STMicroelectronics/stm32f1xx-hal-driver/blob/master/Src/stm32f1xx_hal_i2c.c)。
- [TCA9548A](https://www.ti.com/product/TCA9548A) 在各次选通事务结束后保留控制字。本例假设没有其他任务修改开关，也没有外部复位。两颗 [TMP102](https://www.ti.com/lit/ds/symlink/tmp102.pdf) 地址脚接地，模拟普通 12 位模式的 0x00 温度寄存器。模仿 HAL 调用并不覆盖全部器件寄存器。
- 每个顺序独立启动一个子进程。同一顺序内保留 C 静态变量和总线状态。每次 HAL 调用都会停下来，等待 Python 按当前拓扑计算结果，再让 C 代码继续。程序保留标准输入和标准错误用于通信，标准输出丢弃。
- 仅运行可信 C 代码，候选补丁也应先审查。程序会编译并执行主机原生代码，临时目录和超时机制没有提供安全沙箱。默认编译和每条回放序列各限 5 秒，每条序列最多 256 次采样、4096 次 HAL 事务，单次传输 1 至 256 字节。
- 不模拟中断、DMA、时钟拉伸、实际 HAL 等待时长、电气特性或硬件故障。宏追踪直接 HAL 调用处的源文件、函数和行号。若外层还有自定义宏，编译器报告的行号可能指向外层调用。

## 复现验证

以下命令均从仓库根目录执行。主机回放测试需要 Python 3.11 和本机 GCC。

```sh
python -m unittest discover -s tests -p test_runner.py -v
```

**可选的 Cortex-M3 目标检查**需要 [Arm GNU Toolchain](https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads) 的 `arm-none-eabi-gcc` 与 `arm-none-eabi-nm`，以及完整的 [STM32CubeF1](https://www.st.com/en/embedded-software/stm32cubef1.html)。脚本默认查找用户目录 `STM32Cube/Repository` 下版本号最高的 F1 包。也可以通过 `--cube` 指定含 `package.xml` 的目录，或通过 `--source` 单独检查修复后的采集文件。

```sh
python examples/firmware/check_arm.py
python examples/firmware/check_arm.py --cube /path/to/STM32Cube_FW_F1_V1.8.7 --source examples/firmware/acquire.c
```

[本次编译记录](arm-check.json) 包含源码 SHA-256、工具版本、编译选项和待链接符号。实测 STM32CubeF1 1.8.7 与 Arm GNU 13.3.1。脚本使用 SDK 的 F103RB Nucleo 模板启用 HAL 模块，按 F103xB 器件族编译，核对编译依赖与外部符号。四份目标文件均引用 `HAL_I2C_Master_Transmit`、`HAL_I2C_Mem_Read` 和 `hi2c1`。这一步只生成目标文件，未配置具体板卡的时钟、GPIO 或启动文件，未链接或烧录。
