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
    const char *op, I2C_HandleTypeDef *bus, uint16_t address, uint16_t reg,
    uint16_t width, uint8_t *data, uint16_t size, uint32_t timeout,
    const char *file, int line, const char *func);

#define HAL_I2C_Master_Transmit(bus, addr, data, len, ms) \
    wa_exchange("tx", bus, addr, 0, 0, data, len, ms, __FILE__, __LINE__, __func__)
#define HAL_I2C_Master_Receive(bus, addr, data, len, ms) \
    wa_exchange("rx", bus, addr, 0, 0, data, len, ms, __FILE__, __LINE__, __func__)
#define HAL_I2C_Mem_Read(bus, addr, reg, width, data, len, ms) \
    wa_exchange("mem_read", bus, addr, reg, width, data, len, ms, __FILE__, __LINE__, __func__)
#define HAL_I2C_Mem_Write(bus, addr, reg, width, data, len, ms) \
    wa_exchange("mem_write", bus, addr, reg, width, data, len, ms, __FILE__, __LINE__, __func__)

#endif
