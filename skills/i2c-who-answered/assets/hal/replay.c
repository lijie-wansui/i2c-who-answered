/* Host driver. Owned by the runner, never linked into target firmware.
 * stderr carries the request stream. stdout can still be used by firmware.
 * Each request blocks until stdin supplies the simulated HAL result. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "stm32f1xx_hal.h"

I2C_HandleTypeDef hi2c1;
static int wa_step;

static void wa_fail(const char *reason)
{
    fprintf(stderr, "ERROR\t%s\n", reason);
    exit(EXIT_FAILURE);
}

static unsigned wa_receive(unsigned limit)
{
    unsigned value;
    if (scanf("%u", &value) != 1 || value > limit)
        wa_fail("Bad HAL reply");
    return value;
}

static HAL_StatusTypeDef wa_exchange(
    const char *op, I2C_HandleTypeDef *bus, uint16_t address, uint16_t reg,
    uint16_t width, uint8_t *data, uint16_t size, uint32_t timeout,
    const char *file, int line, const char *func)
{
    (void)timeout;
    int reading = !strcmp(op, "rx") || !strcmp(op, "mem_read");
    int mem = !strncmp(op, "mem_", 4);
    if (bus != &hi2c1)
        wa_fail("Only hi2c1 is supported");
    if (!data || size < 1 || size > 256)
        wa_fail("HAL transfer requires a buffer of 1 to 256 bytes");
    if (mem && width != I2C_MEMADD_SIZE_8BIT && width != I2C_MEMADD_SIZE_16BIT)
        wa_fail("Expected I2C_MEMADD_SIZE_8BIT or I2C_MEMADD_SIZE_16BIT");

    int reg_size = mem ? (width == I2C_MEMADD_SIZE_8BIT ? 1 : 2) : 0;
    fprintf(stderr, "HAL\t%d\t%s\t%d\t%d\t%d\t%d\t%s\t%d\t%s\t",
            wa_step, op, address, reg, reg_size, size, file, line, func);
    if (!reading)
        for (int i = 0; i < size; i++)
            fprintf(stderr, "%02x", (unsigned)data[i]);
    fputc('\n', stderr);
    fflush(stderr);

    HAL_StatusTypeDef status = (HAL_StatusTypeDef)wa_receive(HAL_TIMEOUT);
    if (reading && status == HAL_OK)
        for (int i = 0; i < size; i++)
            data[i] = (uint8_t)wa_receive(255);
    return status;
}

/* Including the file supports static entry points and preserves __LINE__. */
#include "candidate.c"
_Static_assert(_Generic(&WA_ENTRY, HAL_StatusTypeDef (*)(int, int16_t *): 1, default: 0),
               "Expected HAL_StatusTypeDef entry(int side, int16_t *raw)");

int main(int argc, char **argv)
{
    if (argc != 2)
        wa_fail("Expected a sequence");
    for (wa_step = 0; argv[1][wa_step]; wa_step++) {
        int side = argv[1][wa_step] - '0';
        if (side != 0 && side != 1)
            wa_fail("Expected side 0 or 1");
        int16_t raw = 0;
        HAL_StatusTypeDef status = WA_ENTRY(side, &raw);
        fprintf(stderr, "DONE\t%d\t%d\t%d\n", wa_step, (int)status, (int)raw);
        fflush(stderr);
    }
    return EXIT_SUCCESS;
}
