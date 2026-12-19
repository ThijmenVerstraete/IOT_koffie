#include "servo.h"

#if defined (CY_USING_HAL)
#include "cyhal.h"
#endif

#include "cybsp.h"

#define SERVO_PIN      P9_2
#define PWM_FREQ_HZ    50u
#define MIN_PULSE_US   1000.0f
#define MAX_PULSE_US   2000.0f
#define PERIOD_US      20000.0f

static cyhal_pwm_t servo_pwm;

void servo_init(void)
{
    cyhal_pwm_init(&servo_pwm, SERVO_PIN, NULL);
    cyhal_pwm_start(&servo_pwm);

    set_servo_angle(90.0f);
}

void set_servo_angle(float angle_deg)
{
    if(angle_deg < 0.0f)
        angle_deg = 0.0f;

    if(angle_deg > 180.0f)
        angle_deg = 180.0f;

    float pulse_us =
        MIN_PULSE_US +
        (angle_deg / 180.0f) *
        (MAX_PULSE_US - MIN_PULSE_US);

    float duty_percent =
        (pulse_us / PERIOD_US) * 100.0f;

    cyhal_pwm_set_duty_cycle(
            &servo_pwm,
            duty_percent,
            PWM_FREQ_HZ);
}