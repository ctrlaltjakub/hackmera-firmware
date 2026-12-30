/* Functional register information only. See docs/RESEARCH.md. */
#include "sensor.h"

static int sample(SensorBus *bus,unsigned addr,unsigned reg) {
    return bus->get(bus->user,addr,addr==SP_ADDR?8:16,reg);
}
static bool page(SensorBus *bus,unsigned target) {
    return bus->select_sp_page(bus->user,target) && sample(bus,SP_ADDR,0xfd)==(int)target;
}
SensorKind identify_one(SensorBus *bus,unsigned addr,Reading *r) {
    clear(r,sizeof *r);
    r->original_page=r->last_page=255;
    if(!bus || !bus->get || (addr!=SP_ADDR && addr!=OV_ADDR)) return UNIDENTIFIED;
    r->address=addr;
    bool sp=addr==SP_ADDR,switched=false;
    const unsigned high=sp?2:0x300a;
    if(sp) {
        int initial=sample(bus,addr,0xfd);
        if(initial<0 || initial>255) {
            r->status=initial==SENSOR_ABSENT?NO_REPLY:UNSTABLE;
            return UNIDENTIFIED;
        }
        r->original_page=initial;
        if(initial!=sample(bus,addr,0xfd)) { r->status=UNSTABLE; return UNIDENTIFIED; }
        if(initial) {
            if(initial>2 || !bus->select_sp_page) { r->status=WRONG_PAGE; return UNIDENTIFIED; }
            switched=true;
            if(!page(bus,0)) { r->status=WRONG_PAGE; goto restore; }
        }
    }
    /* Reverse the order in the middle to expose a stale bus reply. */
    for(unsigned n=0;n<3;n++) {
        unsigned flip=n&1;
        int a=sample(bus,addr,high+flip), b=sample(bus,addr,high+1-flip);
        if(a<0 || b<0 || a>255 || b>255) {
            r->status=(!sp && !n && a==SENSOR_ABSENT && b==SENSOR_ABSENT)?NO_REPLY:UNSTABLE;
            goto restore;
        }
        r->pairs[n]=flip?(b<<8)|a:(a<<8)|b;
        if(n && r->pairs[n]!=r->pairs[0]) { r->status=UNSTABLE; goto restore; }
    }
    r->status=(r->pairs[0]==(sp?SP_ID:OV_ID))?MATCH:OTHER_ID;
    if(sp && sample(bus,addr,0xfd)!=0) r->status=UNSTABLE;
restore:
    if(switched) {
        bool ok=page(bus,r->original_page);
        if(!ok) ok=page(bus,r->original_page);
        if(!ok) r->status=RESTORE_FAILED;
    }
    if(sp) {
        r->last_page=sample(bus,addr,0xfd);
        if(r->last_page!=r->original_page) r->status=RESTORE_FAILED;
    }
    if(r->status!=MATCH) return UNIDENTIFIED;
    return sp?SUPERPIX_140A:OMNIVISION_9732;
}

SensorKind identify_cold(SensorBus *bus,Reading out[2]) {
    if(!bus || !bus->get || !out) return UNIDENTIFIED;
    SensorBus cold=*bus;
    cold.select_sp_page=NULL;
    SensorKind sp=identify_one(&cold,SP_ADDR,out);
    SensorKind ov=identify_one(&cold,OV_ADDR,out+1);
    /* One stable ID and silence at the other address. An ACK alone, an
     * address echo or inconsistent replies never authorize a driver. */
    /* A dropped first address byte cannot count as absence. Check
     * again after both ID attempts, without selecting another page. */
    if(sp && out[1].status==NO_REPLY) {
        if(sample(&cold,OV_ADDR,0x300a)==SENSOR_ABSENT) return sp;
        out[1].status=UNSTABLE;
    }
    if(ov && out[0].status==NO_REPLY) {
        if(sample(&cold,SP_ADDR,0xfd)==SENSOR_ABSENT &&
           sample(&cold,SP_ADDR,0xfd)==SENSOR_ABSENT) return ov;
        out[0].status=UNSTABLE;
    }
    return UNIDENTIFIED;
}
