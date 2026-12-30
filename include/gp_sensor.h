#ifndef HM_GP_SENSOR_H
#define HM_GP_SENSOR_H
#include "sensor.h"

/* SCL = B1, SDA = B2 on the candidate wiring. Caller owns both pins.
 * The measured 144 MHz profile uses a 562.5 kHz timer (core/256). */
typedef struct {
    u32 core_hz;
    bool exclusive;
    bool stalled;
    bool known_running_sp;
} GpWire;
SensorBus gp_sensor(GpWire *wire);
/* No pin changes, power control, clock gating, or reset are done at startup.
 * ID reads require configured lines and a running sensor oscillator. */
bool gp_sensor_ready(GpWire *wire);
#endif
