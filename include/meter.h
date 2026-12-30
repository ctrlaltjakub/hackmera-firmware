#ifndef HM_METER_H
#define HM_METER_H
#include "media.h"
#include "sensor.h"

/* Products are measured in rows times sixteenths of unity gain. The caller
 * supplies the qualified timing for this stream, never just a sensor ID. */
typedef struct {
    unsigned line_ns,frame_rows,min_rows,margin,max_gain16,mains_hz;
} SensorTiming;
typedef struct { unsigned rows,gain16; } Integration;
typedef struct {
    unsigned level,near_white,clipped,samples;
} Brightness;
typedef struct {
    unsigned dark_count,light_count;
    bool use_flash;
} Meter;
typedef struct {
    Integration next;
    Brightness stats;
    bool dark,change;
} ReadingPlan;
typedef enum { QUICK_VIEW, NORMAL_VIEW, FINE_VIEW } Sampling;

bool raw_preview(const u8 *frame,unsigned size,u8 *gp,Scratch *scratch,Sampling sampling);
bool meter_scene(Meter *meter,const u8 *frame,unsigned size,SensorTiming timing,
                 Integration actual,ReadingPlan *result);
bool timing_ok(SensorTiming timing,Integration value);

/* No bus access here. Only a verified, idle sensor controller may apply
 * the complete plan on a frame boundary. No power, reset or mode writes. */
typedef struct {u16 reg; u8 value;} ExposureWrite;
typedef struct {
    u8 address,bits,count;
    ExposureWrite sequence[4];
} ExposurePlan;
bool exposure_registers(SensorKind kind,SensorTiming timing,Integration request,
                        int active_page,ExposurePlan *out);
#endif
