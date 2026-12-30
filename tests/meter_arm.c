#include "meter.h"
static u8 gp[PREVIEW_SIZE];
static Scratch scratch;
unsigned exercise_arm(const u8 *frame,unsigned sample) {
    if(sample==3) {
        Meter meter={0};ReadingPlan p;
        SensorTiming t={41667,800,4,8,128,50};
        if(!meter_scene(&meter,frame,SENSOR_BYTES,t,(Integration){240,16},&p))return 0;
        return p.stats.level;
    }
    if(!raw_preview(frame,SENSOR_BYTES,gp,&scratch,sample)) return 0;
    return (unsigned)(uintptr_t)gp;
}
