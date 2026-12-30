#ifndef HM_GP_INPUTS_H
#define HM_GP_INPUTS_H
#include "camera.h"

/* Candidate board wiring. The caller must qualify the pinout and set up
 * the input pins before using this port. Never read a different board blind. */
typedef struct {
    unsigned buttons;
    bool external_power;
} GpInputs;
typedef struct {
    unsigned sample[4],next,count;
    u32 last;
} Gauge;

GpInputs gp_inputs(void);
/* One short conversion on an already configured, exclusively owned battery
 * channel. Returns -1 on missing power, wrong channel or completion timeout. */
int gp_read_battery(bool owned);
int gp_gauge(Gauge *state,int adc,u32 ms);
bool gp_battery_ready(const Gauge *state,u32 ms);
#endif
