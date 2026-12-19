#ifndef DEVICE_CONFIG_H_
#define DEVICE_CONFIG_H_

/* Verander dit per PSoC */
#define DEVICE_NUMBER 2

#if DEVICE_NUMBER == 1

#define DEVICE_NAME "PSoC 1"
#define DEVICE_CLIENT_ID "psoc6_client_1"

#define TOPIC_AFSTAND      "psoc1/sensor/afstand"
#define TOPIC_TEMPERATUUR  "psoc1/sensor/temperatuur"
#define TOPIC_OMGEVING     "psoc1/sensor/omgeving"

#define TOPIC_SERVO        "psoc1/servo/hoek"
#define TOPIC_RELAIS       "psoc1/relais/status"

#elif DEVICE_NUMBER == 2

#define DEVICE_NAME "PSoC 2"
#define DEVICE_CLIENT_ID "psoc6_client_2"

#define TOPIC_AFSTAND      "psoc2/sensor/afstand"
#define TOPIC_TEMPERATUUR  "psoc2/sensor/temperatuur"
#define TOPIC_OMGEVING     "psoc2/sensor/omgeving"

#define TOPIC_SERVO        "psoc2/servo/hoek"
#define TOPIC_RELAIS       "psoc2/relais/status"

#else
#error "DEVICE_NUMBER moet 1 of 2 zijn"
#endif

#endif