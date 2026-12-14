/* Local test double for four blocking STM32 HAL calls. Host builds only. */
#ifndef WHOANSWERED_HAL_H
#define WHOANSWERED_HAL_H

#include <stdint.h>

typedef enum { HAL_OK, HAL_ERROR, HAL_BUSY, HAL_TIMEOUT } HAL_StatusTypeDef;
typedef struct { int placeholder; } I2C_HandleTypeDef;
extern I2C_HandleTypeDef hi2c1;

#define HAL_MAX_DELAY UINT32_MAX
#define I2C_MEMADD_SIZE_8BIT  0x01U
#define I2C_MEMADD_SIZE_16BIT 0x10U

/* Add the caller's location without rewriting the acquisition function. */
static HAL_StatusTypeDef wa_exchange(
    const char *file, int line, const char *func, const char *op,
    I2C_HandleTypeDef *bus, uint16_t address, uint16_t reg, uint16_t width,
    uint8_t *data, uint16_t size, uint32_t timeout);

/* GCC 6 expands __LINE__ below a multiline argument list when it is part
 * of a function-like macro. Expand the name first, then its arguments.
 * WA_BEGIN opens the call; the matching WA_*_ARGS macro closes it. */
#define WA_BEGIN(op) wa_exchange(__FILE__, __LINE__, __func__, op,
#define WA_MASTER_ARGS(bus, addr, data, len, ms) \
    (bus), (addr), 0, 0, (data), (len), (ms))
#define WA_MEM_ARGS(bus, addr, reg, width, data, len, ms) \
    (bus), (addr), (reg), (width), (data), (len), (ms))

#define HAL_I2C_Master_Transmit WA_BEGIN("tx") WA_MASTER_ARGS
#define HAL_I2C_Master_Receive  WA_BEGIN("rx") WA_MASTER_ARGS
#define HAL_I2C_Mem_Read        WA_BEGIN("mem_read") WA_MEM_ARGS
#define HAL_I2C_Mem_Write       WA_BEGIN("mem_write") WA_MEM_ARGS

#endif
