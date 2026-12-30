#include "shutter.h"

static bool identified(const Reading *id,SensorKind kind) {
    if(!id || id[0].address!=SP_ADDR || id[1].address!=OV_ADDR) return false;
    bool sp=kind==SUPERPIX_140A;
    if(!sp && kind!=OMNIVISION_9732) return false;
    if(sp && (id[0].original_page || id[0].last_page)) return false;
    const Reading *match=id+(sp?0:1);
    if(match->status!=MATCH || id[sp?1:0].status!=NO_REPLY) return false;
    for(unsigned i=0;i<3;i++)
        if(match->pairs[i]!=(sp?SP_ID:OV_ID)) return false;
    return true;
}
static bool equal(Integration a,Integration b) {
    return a.rows==b.rows && a.gain16==b.gain16;
}
static bool consistent(GpExposure *p) {
    Integration value;
    return gp_exposure_read(p,&value) && equal(value,p->expected);
}
bool gp_exposure_start(GpExposure *p,GpWire *wire,const Reading id[2],GpStream s) {
    if(!p) return false;
    *p=(GpExposure){0};
    SensorTiming t=s.timing;
    if(!wire || !identified(id,s.kind) || !s.owned || !s.window ||
       !s.delay || s.delay>4 || s.max_age>12 ||
       (s.kind==SUPERPIX_140A && (!wire->known_running_sp || t.min_rows<4 || s.delay<2)) ||
       (s.kind==OMNIVISION_9732 && wire->known_running_sp) ||
       !timing_ok(t,(Integration){t.min_rows,16}) || t.margin<4 ||
       t.frame_rows<RAW_HEIGHT+t.margin || t.frame_rows>4095) return false;
    p->wire=wire;
    p->stream=s;
    if(!gp_exposure_read(p,&p->expected) || !consistent(p)) return false;
    p->ready=true;
    return true;
}
static LightResult lost(GpExposure *p) {
    p->ready=p->eligible=false;
    return LIGHT_STOPPED;
}
LightResult gp_exposure_sample(GpExposure *p,u32 frame,Integration *actual) {
    if(!actual) return LIGHT_REJECTED;
    *actual=(Integration){0};
    if(!p || !p->ready) return LIGHT_STOPPED;
    if(!p->stream.owned(p->stream.user) || !gp_sensor_ready(p->wire)) return lost(p);
    if(p->seen && (!((u32)(frame-p->sampled)) || frame-p->sampled>=0x80000000u))
        return LIGHT_OLD;
    p->seen=true;
    p->sampled=frame;
    p->eligible=false;
    /* Before this delay the register file can already contain the new
     * numbers while the image still came from the previous exposure. */
    if(p->settling && (frame-p->boundary>=0x80000000u ||
                       frame-p->boundary<p->stream.delay)) return LIGHT_SETTLING;
    if(!consistent(p)) return lost(p);
    p->settling=false;
    p->eligible=true;
    *actual=p->expected;
    return LIGHT_STABLE;
}
LightResult gp_exposure_apply(GpExposure *p,u32 measured,u32 boundary,Integration next) {
    if(!p || !p->ready) return LIGHT_STOPPED;
    if(!p->eligible || p->sampled!=measured || boundary-measured>p->stream.max_age)
        return LIGHT_OLD;
    if(!timing_ok(p->stream.timing,next)) return LIGHT_REJECTED;
    unsigned before=p->expected.rows*p->expected.gain16,after=next.rows*next.gain16;
    if(after>2*before || before>2*after || equal(p->expected,next)) return LIGHT_REJECTED;
    if(!consistent(p)) return lost(p);
    LightResult result=gp_exposure_send(p,boundary,next);
    if(result==LIGHT_STOPPED) return lost(p);
    if(result==LIGHT_CHANGED) {
        p->eligible=false;
        p->settling=true;
        p->expected=next;
        p->boundary=boundary;
    }
    return result;
}
