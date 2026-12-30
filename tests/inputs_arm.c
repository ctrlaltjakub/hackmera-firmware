#include "gp_inputs.h"
static Gauge g;
int exercise_arm(int cmd,int value,u32 ms) {
    if(cmd==1) return gp_read_battery(value!=0);
    if(cmd==2) return gp_gauge(&g,value,ms);
    if(cmd==3) return gp_battery_ready(&g,ms);
    GpInputs sample=gp_inputs();
    return sample.buttons | sample.external_power<<KEYS;
}
