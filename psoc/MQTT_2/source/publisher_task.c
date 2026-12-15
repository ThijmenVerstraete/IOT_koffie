/******************************************************************************
* File Name:   publisher_task.c
*
* Description: This file contains the task that sets up the user button GPIO 
*              for the publisher and publishes MQTT messages on the topic
*              'MQTT_PUB_TOPIC' to control a device that is actuated by the
*              subscriber task. The file also contains the ISR that notifies
*              the publisher task about the new device state to be published.
*
* Related Document: See README.md
*
*
*******************************************************************************
* Copyright 2020-2025, Cypress Semiconductor Corporation (an Infineon company) or
* an affiliate of Cypress Semiconductor Corporation.  All rights reserved.
*
* This software, including source code, documentation and related
* materials ("Software") is owned by Cypress Semiconductor Corporation
* or one of its affiliates ("Cypress") and is protected by and subject to
* worldwide patent protection (United States and foreign),
* United States copyright laws and international treaty provisions.
* Therefore, you may use this Software only as provided in the license
* agreement accompanying the software package from which you
* obtained this Software ("EULA").
* If no EULA applies, Cypress hereby grants you a personal, non-exclusive,
* non-transferable license to copy, modify, and compile the Software
* source code solely for use in connection with Cypress's
* integrated circuit products.  Any reproduction, modification, translation,
* compilation, or representation of this Software except as specified
* above is prohibited without the express written permission of Cypress.
*
* Disclaimer: THIS SOFTWARE IS PROVIDED AS-IS, WITH NO WARRANTY OF ANY KIND,
* EXPRESS OR IMPLIED, INCLUDING, BUT NOT LIMITED TO, NONINFRINGEMENT, IMPLIED
* WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE. Cypress
* reserves the right to make changes to the Software without notice. Cypress
* does not assume any liability arising out of the application or use of the
* Software or any product or circuit described in the Software. Cypress does
* not authorize its products for use in any products where a malfunction or
* failure of the Cypress product may reasonably be expected to result in
* significant property damage, injury or death ("High Risk Product"). By
* including Cypress's product in a High Risk Product, the manufacturer
* of such system or application assumes all risk of such use and in doing
* so agrees to indemnify Cypress against all liability.
*******************************************************************************/

#include "cyhal.h"
#include "cybsp.h"
#include "FreeRTOS.h"

/* Task header files */
#include "publisher_task.h"
#include "mqtt_task.h"
#include "subscriber_task.h"

/* Configuration file for MQTT client */
#include "mqtt_client_config.h"

/* Middleware libraries */
#include "cy_mqtt_api.h"
#include "cy_retarget_io.h"

#include <stdio.h>

#include "mlx90614.h"

#include <string.h>

#include "task.h"
#include "device_config.h"
#define TRIG_PIN P9_0
#define ECHO_PIN P9_1

/* Low-Power Timer */
#define LPTIMER_COUNTS 32768u //1s
#define LPTIMER_PRIORITY 5u

static cyhal_lptimer_t sensor_timer;
static TaskHandle_t sensor_task_handle = NULL;

static cyhal_gpio_t trig = TRIG_PIN;
static cyhal_gpio_t echo = ECHO_PIN;
static cyhal_timer_t timer_obj;


/******************************************************************************
* Macros
******************************************************************************/
/* Interrupt priority for User Button Input. */
#define USER_BTN_INTR_PRIORITY          (3)

/* The maximum number of times each PUBLISH in this example will be retried. */
#define PUBLISH_RETRY_LIMIT             (10)

/* A PUBLISH message is retried if no response is received within this 
 * time (in milliseconds).
 */
#define PUBLISH_RETRY_MS                (1000)

/* Queue length of a message queue that is used to communicate with the 
 * publisher task.
 */
#define PUBLISHER_TASK_QUEUE_LENGTH     (3u)

/******************************************************************************
* Function Prototypes
*******************************************************************************/
static void publisher_init(void);
static void publisher_deinit(void);
static void isr_button_press(void *callback_arg, cyhal_gpio_event_t event);
void print_heap_usage(char *msg);

/******************************************************************************
* Global Variables
*******************************************************************************/
/* FreeRTOS task handle for this task. */
TaskHandle_t publisher_task_handle;

/* Handle of the queue holding the commands for the publisher task */
QueueHandle_t publisher_task_q;

/* Structure to store publish message information. */
cy_mqtt_publish_info_t publish_info =
{
    .qos = (cy_mqtt_qos_t) MQTT_MESSAGES_QOS,
    .topic = MQTT_PUB_TOPIC,
    .topic_len = (sizeof(MQTT_PUB_TOPIC) - 1),
    .retain = false,
    .dup = false
};

/* Structure that stores the callback data for the GPIO interrupt event. */
cyhal_gpio_callback_data_t cb_data =
{
    .callback = isr_button_press,
    .callback_arg = NULL
};

/******************************************************************************
 * Function Name: publisher_task
 ******************************************************************************
 * Summary:
 *  Task that sets up the user button GPIO for the publisher and publishes 
 *  MQTT messages to the broker. The user button init and deinit operations,
 *  and the MQTT publish operation is performed based on commands sent by other
 *  tasks and callbacks over a message queue.
 *
 * Parameters:
 *  void *pvParameters : Task parameter defined during task creation (unused)
 *
 * Return:
 *  void
 *
 ******************************************************************************/


static void sensor_timer_callback(
    void *callback_arg,
    cyhal_lptimer_event_t event)
{
    (void)callback_arg;
    (void)event;

    BaseType_t higherPriorityTaskWoken = pdFALSE;

    /* Volgende interrupt over 10 seconden */
    cyhal_lptimer_set_delay(
        &sensor_timer,
        LPTIMER_COUNTS
    );

    if (sensor_task_handle != NULL)
    {
        vTaskNotifyGiveFromISR(
            sensor_task_handle,
            &higherPriorityTaskWoken
        );

        portYIELD_FROM_ISR(higherPriorityTaskWoken);
    }
}


float hcsr04_measure(void)
{
    uint32_t startTime;
    uint32_t endTime;

    cyhal_gpio_write(trig, 0);
    cyhal_system_delay_us(2);

    cyhal_gpio_write(trig, 1);
    cyhal_system_delay_us(10);

    cyhal_gpio_write(trig, 0);

    uint32_t timeout = 100000;

while((cyhal_gpio_read(echo) == 0) && timeout--)
{
}

if(timeout == 0)
{
    return -1.0f;
}

startTime = cyhal_timer_read(&timer_obj);

timeout = 100000;

while((cyhal_gpio_read(echo) == 1) && timeout--)
{
}

if(timeout == 0)
{
    return -1.0f;
}

endTime = cyhal_timer_read(&timer_obj);

return (endTime - startTime) / 58.0f;
}
void publisher_task(void *pvParameters)
{
	
    cy_rslt_t result;

    (void) pvParameters;

    publisher_init();

/* Publisher-task handle opslaan */
sensor_task_handle = xTaskGetCurrentTaskHandle();

/* Low-Power Timer initialiseren */
result = cyhal_lptimer_init(&sensor_timer);

if (result != CY_RSLT_SUCCESS)
{
    printf("LPTimer initialisatie mislukt: 0x%08lX\r\n",
           (unsigned long)result);

    vTaskDelete(NULL);
}

/* Timer instellen op 10 seconden */
result = cyhal_lptimer_set_delay(
    &sensor_timer,
    LPTIMER_COUNTS
);

if (result != CY_RSLT_SUCCESS)
{
    printf("LPTimer configuratie mislukt: 0x%08lX\r\n",
           (unsigned long)result);

    vTaskDelete(NULL);
}

/* Interrupt callback registreren */
cyhal_lptimer_register_callback(
    &sensor_timer,
    sensor_timer_callback,
    NULL
);

/* Timerinterrupt inschakelen */
cyhal_lptimer_enable_event(
    &sensor_timer,
    CYHAL_LPTIMER_COMPARE_MATCH,
    LPTIMER_PRIORITY,
    true
);

/* Timer opnieuw laden */
result = cyhal_lptimer_reload(&sensor_timer);

if (result != CY_RSLT_SUCCESS)
{
    printf("LPTimer reload mislukt\r\n");
    vTaskDelete(NULL);
}

printf("LPTimer gestart: interval 10 seconden\r\n");

    publisher_task_q = xQueueCreate(
        PUBLISHER_TASK_QUEUE_LENGTH,
        sizeof(publisher_data_t)
    );
bool mqtt_active = true;

while (true)
{
    publisher_data_t command;

    /* Wachten op timer */
    ulTaskNotifyTake(pdTRUE, portMAX_DELAY);

    /* MQTT-commando's verwerken */
    while (xQueueReceive(
        publisher_task_q,
        &command,
        0
    ) == pdTRUE)
    {
        switch (command.cmd)
        {
            case PUBLISHER_DEINIT:
                mqtt_active = false;
                printf("MQTT publisher gepauzeerd\r\n");
                break;

            case PUBLISHER_INIT:
                mqtt_active = true;
                printf("MQTT publisher hervat\r\n");
                break;

            default:
                break;
        }
    }

    if (!mqtt_active)
    {
        continue;
    }
        float afstand = hcsr04_measure();

        char afstand_payload[32];

        if (afstand >= 0.0f)
        {
            snprintf(
                afstand_payload,
                sizeof(afstand_payload),
                "%.1f",
                afstand
            );

            publish_info.topic = TOPIC_AFSTAND;
			publish_info.topic_len = sizeof(TOPIC_AFSTAND) - 1;

            publish_info.payload = afstand_payload;
            publish_info.payload_len =
                strlen(afstand_payload);

            result = cy_mqtt_publish(
                mqtt_connection,
                &publish_info
            );

            if (result == CY_RSLT_SUCCESS)
            {
                printf("Afstand = %.1f cm\r\n", afstand);
            }
            else
            {
                printf("Afstand MQTT publish mislukt\r\n");
            }
        }
        else
        {
            printf("HC-SR04 meetfout\r\n");
        }

        /* =====================================
         * 2. MLX90614 OBJECTTEMPERATUUR
         * ===================================== */

        float object_temp;

        result = MLX90614_ReadTemp(
            MLX90614_TEMP_OBJ,
            &object_temp
        );

        if (result == CY_RSLT_SUCCESS)
        {
            char temp_payload[32];

            snprintf(
                temp_payload,
                sizeof(temp_payload),
                "%.2f",
                object_temp
            );

            printf(
                "Objecttemperatuur = %.2f C\r\n",
                object_temp
            );

            publish_info.topic = TOPIC_TEMPERATUUR;
			publish_info.topic_len = sizeof(TOPIC_TEMPERATUUR) - 1;

            publish_info.payload = temp_payload;
            publish_info.payload_len =
                strlen(temp_payload);

            result = cy_mqtt_publish(
                mqtt_connection,
                &publish_info
            );

            if (result != CY_RSLT_SUCCESS)
            {
                printf("Temperatuur MQTT publish mislukt\r\n");
            }
        }
        else
        {
            printf("MLX90614 objecttemperatuur meetfout\r\n");
        }

        /* =====================================
         * 3. MLX90614 OMGEVINGSTEMPERATUUR
         * ===================================== */

        float omgeving_temp;

        result = MLX90614_ReadTemp(
            MLX90614_TEMP_AMB,
            &omgeving_temp
        );

        if (result == CY_RSLT_SUCCESS)
        {
            char omgeving_payload[32];

            snprintf(
                omgeving_payload,
                sizeof(omgeving_payload),
                "%.2f",
                omgeving_temp
            );

            printf(
                "Omgevingstemperatuur = %.2f C\r\n",
                omgeving_temp
            );

            publish_info.topic = TOPIC_OMGEVING;
			publish_info.topic_len = sizeof(TOPIC_OMGEVING) - 1;

            publish_info.payload = omgeving_payload;
            publish_info.payload_len =
                strlen(omgeving_payload);

            result = cy_mqtt_publish(
                mqtt_connection,
                &publish_info
            );

            if (result != CY_RSLT_SUCCESS)
            {
                printf("Omgeving MQTT publish mislukt\r\n");
            }
        }
        else
        {
            printf("MLX90614 omgevingstemperatuur meetfout\r\n");
        }

        printf("----------------------------\r\n");

        
    }
}

/******************************************************************************
 * Function Name: publisher_init
 ******************************************************************************
 * Summary:
 *  Function that initializes and sets-up the user button GPIO pin along with  
 *  its interrupt.
 * 
 * Parameters:
 *  void
 *
 * Return:
 *  void
 *
 ******************************************************************************/
static void publisher_init(void)
{
    cyhal_gpio_init(trig,
                    CYHAL_GPIO_DIR_OUTPUT,
                    CYHAL_GPIO_DRIVE_STRONG,
                    false);

    cyhal_gpio_init(echo,
                    CYHAL_GPIO_DIR_INPUT,
                    CYHAL_GPIO_DRIVE_NONE,
                    false);

    cyhal_timer_init(&timer_obj, NC, NULL);

    const cyhal_timer_cfg_t cfg =
    {
        .compare_value = 0,
        .period = 0xFFFFFFFF,
        .direction = CYHAL_TIMER_DIR_UP,
        .is_compare = false,
        .is_continuous = true,
        .value = 0
    };

    cyhal_timer_configure(&timer_obj, &cfg);
    cyhal_timer_set_frequency(&timer_obj, 1000000);
    cyhal_timer_start(&timer_obj);

    cy_rslt_t result = MLX90614_Init();

if (result == CY_RSLT_SUCCESS)
{
    printf("MLX90614 succesvol geinitialiseerd\r\n");
}
else
{
    printf("MLX90614 initialisatie mislukt: 0x%08lX\r\n",
           (unsigned long)result);
}

printf("HC-SR04 + MLX90614 MQTT publisher gestart\r\n");
}

/******************************************************************************
 * Function Name: publisher_deinit
 ******************************************************************************
 * Summary:
 *  Cleanup function for the publisher task that disables the user button  
 *  interrupt and deinits the user button GPIO pin.
 *
 * Parameters:
 *  void
 *
 * Return:
 *  void
 *
 ******************************************************************************/
static void publisher_deinit(void)
{
    /* Deregister the ISR and disable the interrupt on the user button. */
    cyhal_gpio_register_callback(CYBSP_USER_BTN, &cb_data);
    cyhal_gpio_enable_event(CYBSP_USER_BTN, CYHAL_GPIO_IRQ_FALL,
                            USER_BTN_INTR_PRIORITY, false);
    cyhal_gpio_free(CYBSP_USER_BTN);
}

/******************************************************************************
 * Function Name: isr_button_press
 ******************************************************************************
 * Summary:
 *  GPIO interrupt service routine. This function detects button
 *  presses and sends the publish command along with the data to be published 
 *  to the publisher task over a message queue. Based on the current device 
 *  state, the publish data is set so that the device state gets toggled.
 *
 * Parameters:
 *  void *callback_arg : pointer to variable passed to the ISR (unused)
 *  cyhal_gpio_event_t event : GPIO event type (unused)
 *
 * Return:
 *  void
 *
 ******************************************************************************/
static void isr_button_press(void *callback_arg, cyhal_gpio_event_t event)
{
    BaseType_t xHigherPriorityTaskWoken = pdFALSE;
    publisher_data_t publisher_q_data;

    /* To avoid compiler warnings */
    (void) callback_arg;
    (void) event;

    /* Assign the publish command to be sent to the publisher task. */
    publisher_q_data.cmd = PUBLISH_MQTT_MSG;

    /* Assign the publish message payload so that the device state toggles. */
    if (current_device_state == DEVICE_ON_STATE)
    {
        publisher_q_data.data = (char *)MQTT_DEVICE_OFF_MESSAGE;
    }
    else
    {
        publisher_q_data.data = (char *)MQTT_DEVICE_ON_MESSAGE;
    }

    /* Send the command and data to publisher task over the queue */
    xQueueSendFromISR(publisher_task_q, &publisher_q_data, &xHigherPriorityTaskWoken);
    portYIELD_FROM_ISR(xHigherPriorityTaskWoken);
}

/* [] END OF FILE */
