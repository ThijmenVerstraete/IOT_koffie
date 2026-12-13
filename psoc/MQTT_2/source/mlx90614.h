#ifndef MLX90614_H_
#define MLX90614_H_

#include "cyhal.h"
#include <stdint.h>

#define MLX90614_ADDR       0x5A
#define MLX90614_TEMP_AMB   0x06
#define MLX90614_TEMP_OBJ   0x07

cy_rslt_t MLX90614_Init(void);

cy_rslt_t MLX90614_ReadTemp(
    uint8_t reg,
    float *temperature
);

#endif