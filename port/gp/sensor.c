#include "shutter.h"

/* Two-wire sensor control, MSB first. Transactions are bounded. The only
 * data write exposed by this probe is a known SP sensor's page selection. */
static volatile u32 *const pins=(volatile u32 *)(uintptr_t)0xc0000020;
static volatile const u32 *const timer_mode=(volatile const u32 *)(uintptr_t)0xc0020060;
static volatile const u32 *const counter=(volatile const u32 *)(uintptr_t)0xc0020070;
enum { LEVEL,LATCH,OUTPUT,DRIVE,ALTERNATE };
enum { CLOCK=2,DATA=4,LINES=CLOCK|DATA };

static void settle(GpWire *w) {
    u16 begin=*counter;
    /* At least 5 us at core/256. Count an extra edge because the first
     * sampled tick may already be nearly complete. */
    unsigned required=1+(w->core_hz+51199999u)/51200000u;
    for(unsigned tries=0;tries<1024;tries++) if((u16)(*counter-begin)>=required) return;
    w->stalled=true;
}
bool gp_sensor_ready(GpWire *w) {
    if(!w || !w->exclusive || w->stalled || w->core_hz<24000000 || w->core_hz>144000000 ||
       *timer_mode!=0xa061 || pins[ALTERNATE]&LINES || (pins[OUTPUT]&LINES)!=LINES ||
       (pins[DRIVE]&LINES)!=LINES || (pins[LATCH]&LINES)!=LINES ||
       (pins[LEVEL]&LINES)!=LINES) return false;
    settle(w);
    return !w->stalled && (pins[LEVEL]&LINES)==LINES;
}
static void drive(unsigned line,bool high) {
    if(high) pins[LATCH]|=line;
    else pins[LATCH]&=~line;
}
static void begin(GpWire *w) {
    drive(DATA,false);
    settle(w);
    drive(CLOCK,false);
}
static void stop(GpWire *w) {
    drive(DATA,false);
    settle(w);
    drive(CLOCK,true);
    settle(w);
    drive(DATA,true);
    settle(w);
}
static void output(GpWire *w,bool bit) {
    drive(DATA,bit);
    settle(w);
    drive(CLOCK,true);
    settle(w);
    drive(CLOCK,false);
}
static unsigned input(GpWire *w,unsigned n) {
    /* Release data for the full input phase, including setup and hold. */
    pins[DRIVE]&=~DATA;
    pins[OUTPUT]&=~DATA;
    unsigned result=0;
    for(unsigned i=0;i<n;i++) {
        settle(w);
        drive(CLOCK,true);
        settle(w);
        result=result*2+((pins[LEVEL]&DATA)!=0);
        drive(CLOCK,false);
    }
    settle(w);
    pins[DRIVE]|=DATA;
    pins[OUTPUT]|=DATA;
    return result;
}
static bool send(GpWire *w,u8 data) {
    for(unsigned mask=128;mask;mask>>=1) output(w,(data&mask)!=0);
    /* Restrict identification to sensors that actually acknowledge. The
     * independent repeated ID read still decides whether one is supported. */
    return input(w,1)==0 && !w->stalled;
}
static bool pointer(GpWire *w,unsigned addr,unsigned width,unsigned reg) {
    begin(w);
    return send(w,addr*2) && (width==8 || send(w,reg>>8)) && send(w,reg);
}
static int read_register(GpWire *w,unsigned addr,unsigned width,unsigned reg) {
    if(!gp_sensor_ready(w)) return SENSOR_IO_ERROR;
    begin(w);
    bool acknowledged=send(w,addr*2);
    bool selected=acknowledged && (width==8 || send(w,reg>>8)) && send(w,reg);
    stop(w);
    if(!gp_sensor_ready(w)) return SENSOR_IO_ERROR;
    if(!acknowledged) return SENSOR_ABSENT;
    if(!selected) return SENSOR_IO_ERROR;
    begin(w);
    int value=SENSOR_IO_ERROR;
    if(send(w,addr*2+1)) {
        value=input(w,8);
        output(w,true);  /* one byte only */
    }
    stop(w);
    return gp_sensor_ready(w)?value:SENSOR_IO_ERROR;
}
static int read_address(void *user,unsigned addr,unsigned width,unsigned reg) {
    if(addr==SP_ADDR) {
        if(width!=8 || (reg!=0xfd && reg!=2 && reg!=3)) return SENSOR_IO_ERROR;
    } else if(addr!=OV_ADDR || width!=16 || (reg!=0x300a && reg!=0x300b)) return SENSOR_IO_ERROR;
    return read_register(user,addr,width,reg);
}
static bool select_page(void *user,unsigned page) {
    GpWire *w=user;
    if(!w || !w->known_running_sp || page>2 || !gp_sensor_ready(w)) return false;
    bool ok=pointer(w,SP_ADDR,8,0xfd) && send(w,page);
    stop(w);
    return ok && !w->stalled;
}
SensorBus gp_sensor(GpWire *w) {
    return (SensorBus){w,read_address,w && w->known_running_sp?select_page:NULL};
}

/* Streaming exposure. Never select a page, change the stream, adjust the
 * clocks or reset a sensor. Ownership also covers mode and frame timing. */
static bool owned(GpExposure *p) {
    return p->stream.owned(p->stream.user) &&
        p->wire->known_running_sp==(p->stream.kind==SUPERPIX_140A);
}
static int read_light(GpExposure *p,unsigned reg) {
    if(!owned(p)) return SENSOR_IO_ERROR;
    return p->stream.kind==SUPERPIX_140A ? read_register(p->wire,SP_ADDR,8,reg)
                                        : read_register(p->wire,OV_ADDR,16,reg);
}
bool gp_exposure_read(GpExposure *p,Integration *value) {
    bool sp=p->stream.kind==SUPERPIX_140A;
    SensorTiming t=p->stream.timing;
    if(sp) {
        if(read_light(p,0xfd)!=1 || read_light(p,0x0d)!=0x10) return false;
    } else if(p->stream.kind!=OMNIVISION_9732 || read_light(p,0x3503)!=3 ||
              read_light(p,0x3500)!=0 || read_light(p,0x350a)!=0) return false;
    if(read_light(p,sp?0x0e:0x380e)!=(int)(t.frame_rows>>8) ||
       read_light(p,sp?0x0f:0x380f)!=(int)(t.frame_rows&255)) return false;
    int high=read_light(p,sp?3:0x3501);
    if(high<0) return false;
    int low=read_light(p,sp?4:0x3502);
    if(low<0 || (!sp && (low&15))) return false;
    int gain=read_light(p,sp?0x24:0x350b);
    if(gain<0 || (sp && read_light(p,0xfd)!=1) || !owned(p)) return false;
    unsigned rows=high*256+low;
    *value=(Integration){sp?rows:rows>>4,gain};
    return timing_ok(t,*value);
}
LightResult gp_exposure_send(GpExposure *p,u32 at,Integration next) {
    ExposurePlan plan;
    GpWire *w=p->wire;
    if(!p->ready || !p->eligible ||
       !exposure_registers(p->stream.kind,p->stream.timing,next,
                          p->stream.kind==SUPERPIX_140A?1:-1,&plan)) return LIGHT_STOPPED;
    for(unsigned i=0;i<plan.count;i++) {
        if(!owned(p) || !gp_sensor_ready(w)) return LIGHT_STOPPED;
        if(!p->stream.window(p->stream.user,at,plan.count-i))
            return i?LIGHT_STOPPED:LIGHT_MISSED;
        ExposureWrite v=plan.sequence[i];
        bool ok=pointer(w,plan.address,plan.bits,v.reg) && send(w,v.value);
        stop(w);
        if(!ok || !gp_sensor_ready(w)) return LIGHT_STOPPED;
    }
    if(!owned(p) || !p->stream.window(p->stream.user,at,0)) return LIGHT_STOPPED;
    return LIGHT_CHANGED;
}
