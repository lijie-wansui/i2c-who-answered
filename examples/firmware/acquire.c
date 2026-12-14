#include <stdint.h>
#include "stm32f1xx_hal.h"

extern I2C_HandleTypeDef hi2c1;

enum { MUX_ADDR = 0x70, TMP_ADDR = 0x48, TIMEOUT_MS = 30 };

/* side: 0 = left, 1 = right. Only consume *raw on HAL_OK. */
HAL_StatusTypeDef read_temperature(int side, int16_t *raw)
{
    static int cached_side = -1;
    HAL_StatusTypeDef status;
    uint8_t bytes[2];

    if (!raw || (side != 0 && side != 1))
        return HAL_ERROR;

    /* Keep the last successful selection across samples. */
    if (cached_side && cached_side != side) {
        uint8_t mask = (uint8_t)(1U << side);
        status = HAL_I2C_Master_Transmit(&hi2c1, MUX_ADDR << 1, &mask, 1, TIMEOUT_MS);
        if (status != HAL_OK)
            return status;
        cached_side = side;
    }

    status = HAL_I2C_Mem_Read(&hi2c1, TMP_ADDR << 1, 0x00, I2C_MEMADD_SIZE_8BIT,
                              bytes, sizeof bytes, TIMEOUT_MS);
    if (status != HAL_OK)
        return status;

    /* TMP102 in normal 12-bit mode, signed, in units of 1/16 degree C. */
    int code = (bytes[0] << 4) | (bytes[1] >> 4);
    *raw = (int16_t)(code >= 0x800 ? code - 0x1000 : code);
    return HAL_OK;
}
