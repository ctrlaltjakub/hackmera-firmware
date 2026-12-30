#include "gp_timer.h"
static GpTimer timer;
unsigned exercise_arm(unsigned action,const volatile u32 *coarse) {
    if(action==0) return gp_timer_start(&timer,coarse);
    if(action==1) return gp_timer_sample(&timer);
    if(action==2) return gp_micros(&timer);
    if(action==3) return gp_millis(&timer);
    return timer.valid;
}
