#ifndef HM_GP_SHUTTER_H
#define HM_GP_SHUTTER_H
#include "gp_exposure.h"

/* Internal interface to the two-wire driver. No arbitrary register access. */
bool gp_exposure_read(GpExposure *,Integration *);
LightResult gp_exposure_send(GpExposure *,u32,Integration);
#endif
