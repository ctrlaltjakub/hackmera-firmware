#include "gp_exposure.h"

/* Standalone emulator. Private state survives successive sensor frames. */
static GpWire wire={144000000,true,false,false};
static GpExposure port;
static Reading probe[2];
static bool owner=true;
static u32 allowed,window_limit;
static Meter meter;
static bool owned(void *context) { return context==&wire && owner; }
static bool window(void *context,u32 frame,unsigned left) {
    return owned(context) && frame==allowed && left<=4 && 4-left<window_limit;
}
static u32 *const report=(u32 *)(uintptr_t)0x400000;
int exercise_arm(int command,u32 serial,unsigned a,unsigned b) {
    switch(command) {
    case 'i': {
        SensorBus bus=gp_sensor(&wire);
        return identify_cold(&bus,probe);
    }
    case 's': {
        GpStream stream={a,{41667,800,4,8,128,50},b,5,&wire,owned,window};
        wire.known_running_sp=a==SUPERPIX_140A;
        if(serial==1) probe[a-1].pairs[1]^=1;
        if(serial==2) probe[2-a].status=UNSTABLE;
        if(serial==3) stream.window=NULL;
        if(serial==4) stream.timing.margin=3;
        if(serial==5) stream.timing.frame_rows=700;
        return gp_exposure_start(&port,&wire,probe,stream);
    }
    case 'p':
        owner=a;
        return owner;
    case 'w':
        allowed=serial;
        window_limit=a;
        return true;
    case 'm':
    case 'r': {
        Integration value;
        LightResult result=gp_exposure_sample(&port,serial,&value);
        report[0]=value.rows;
        report[1]=value.gain16;
        report[2]=report[3]=report[4]=report[5]=0;
        if(result!=LIGHT_STABLE || command=='r') return result;
        ReadingPlan plan;
        if(!meter_scene(&meter,(const u8 *)(uintptr_t)0x410000,SENSOR_BYTES,
                        port.stream.timing,value,&plan)) return -1;
        report[2]=plan.next.rows;
        report[3]=plan.next.gain16;
        report[4]=plan.stats.level;
        report[5]=plan.change;
        return result;
    }
    case 'a':
        return gp_exposure_apply(&port,serial,allowed,(Integration){a,b});
    default:return -1;
    }
}
