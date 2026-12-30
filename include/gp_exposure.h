#ifndef HM_GP_EXPOSURE_H
#define HM_GP_EXPOSURE_H
#include "gp_sensor.h"
#include "meter.h"

/* A qualified streaming profile supplies actual sensor frame numbers, even
 * across dropped frames. The board owns timing, mode and exclusive access.
 * window must reserve the entire remaining transaction before each write.
 * There is no profile derived solely from an ID or a user's settings. */
typedef struct {
    SensorKind kind;
    SensorTiming timing;
    unsigned delay, max_age;
    void *user;
    bool (*owned)(void *);
    bool (*window)(void *,u32 boundary,unsigned writes_left);
} GpStream;

typedef struct {
    GpStream stream;
    GpWire *wire;
    Integration expected;
    u32 sampled,boundary;
    bool ready,seen,settling,eligible;
} GpExposure;

typedef enum {
    LIGHT_STOPPED, LIGHT_OLD, LIGHT_SETTLING, LIGHT_STABLE,
    LIGHT_MISSED, LIGHT_REJECTED, LIGHT_CHANGED
} LightResult;

bool gp_exposure_start(GpExposure *,GpWire *,const Reading identity[2],GpStream);
LightResult gp_exposure_sample(GpExposure *,u32 frame,Integration *confirmed);
LightResult gp_exposure_apply(GpExposure *,u32 measured,u32 boundary,Integration next);
#endif
