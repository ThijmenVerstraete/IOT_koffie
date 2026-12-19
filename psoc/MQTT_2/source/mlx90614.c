#include "mlx90614.h"
#include "cyhal.h"
#include "cybsp.h"

#define I2C_SDA P6_1
#define I2C_SCL P6_0

static cyhal_i2c_t i2c;

static cyhal_i2c_cfg_t i2c_config =
{
    .is_slave = false,
    .address = 0,
    .frequencyhal_hz = 100000
};

/* MLX90614 initialiseren */

cy_rslt_t MLX90614_Init(void)
{
    cy_rslt_t result;

    result = cyhal_i2c_init(
        &i2c,
        I2C_SDA,
        I2C_SCL,
        NULL
    );

    if (result != CY_RSLT_SUCCESS)
    {
        return result;
    }

    result = cyhal_i2c_configure(
        &i2c,
        &i2c_config
    );

    if (result != CY_RSLT_SUCCESS)
    {
        cyhal_i2c_free(&i2c);
    }

    return result;
}

/* Temperatuur uitlezen */

cy_rslt_t MLX90614_ReadTemp(
    uint8_t reg,
    float *temperature
)
{
    uint8_t data[3];
    uint8_t command = reg;

    cy_rslt_t result;

    result = cyhal_i2c_master_write(
        &i2c,
        MLX90614_ADDR,
        &command,
        1,
        0,
        false
    );

    if (result != CY_RSLT_SUCCESS)
    {
        return result;
    }

    result = cyhal_i2c_master_read(
        &i2c,
        MLX90614_ADDR,
        data,
        3,
        0,
        true
    );

    if (result != CY_RSLT_SUCCESS)
    {
        return result;
    }

    uint16_t raw =
        ((uint16_t)data[1] << 8) | data[0];

    *temperature = raw * 0.02f - 273.15f;

    return CY_RSLT_SUCCESS;
}