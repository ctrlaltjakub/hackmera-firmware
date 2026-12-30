#include <assert.h>
#include <stdio.h>
#include "sensor.h"
typedef struct {
    int sp,ov,current,writes,reads,glitch,fail;
} Fixture;
static int get(void *p,unsigned address,unsigned width,unsigned reg) {
    Fixture *f=p;
    assert(address==SP_ADDR || address==OV_ADDR);
    bool sp=address==SP_ADDR;
    assert(width==(sp?8:16));
    int id=sp?f->sp:f->ov;
    if(++f->reads==f->glitch) return 127;
    if(id<0) return id;
    if(sp && reg==0xfd) return f->current;
    assert(!sp || !f->current);
    assert(reg==(sp?2:0x300a) || reg==(sp?3:0x300b));
    return reg&1?id&255:id>>8;
}
static bool set(void *p,unsigned page) {
    Fixture *f=p;
    assert(page<=2);
    ++f->writes;
    if(page && f->fail) return false;
    f->current=page;
    return true;
}
int main(void) {
    Fixture f={.sp=SP_ID,.ov=-1};
    SensorBus b={&f,get,set};
    Reading out[2];
    assert(identify_cold(&b,out)==SUPERPIX_140A);
    f.ov=OV_ID;
    assert(!identify_cold(&b,out));
    f.sp=-1;
    assert(identify_cold(&b,out)==OMNIVISION_9732);
    f.sp=SENSOR_IO_ERROR;
    assert(!identify_cold(&b,out) && out[0].status==UNSTABLE);
    f.sp=SP_ID; f.ov=SENSOR_IO_ERROR;
    assert(!identify_cold(&b,out) && out[1].status==UNSTABLE);
    assert(!identify_cold(NULL,out) && !identify_cold(&b,NULL));
    /* Any one stray response at the other address must stop selection,
     * including the last recheck after a stable ID on the working side. */
    for(int k=0;k<2;k++) {
        f=(Fixture){.sp=k?SP_ID:SENSOR_ABSENT,.ov=k?SENSOR_ABSENT:OV_ID};
        assert(identify_cold(&b,out)==(k?SUPERPIX_140A:OMNIVISION_9732));
        int calls=f.reads;
        for(int i=1;i<=calls;i++) {
            f.glitch=i; f.reads=0;
            assert(!identify_cold(&b,out));
            assert(!f.writes);
        }
    }
    f=(Fixture){.ov=OV_ID}; f.sp=0x3c3c;
    assert(!identify_cold(&b,out));
    f.sp=SP_ID; f.ov=-1; f.current=1;
    assert(!identify_cold(&b,out) && f.writes==0);
    assert(identify_one(&b,SP_ADDR,out)==SUPERPIX_140A && f.current==1 && f.writes==2);
    for(int n=1;n<=10;n++) {
        f.glitch=n; f.reads=0;
        assert(!identify_one(&b,SP_ADDR,out));
        assert(f.current==1);
    }
    f.fail=1;
    assert(!identify_one(&b,SP_ADDR,out) && out->status==RESTORE_FAILED);
    f=(Fixture){.sp=-1,.ov=-1};
    assert(!identify_cold(&b,out));
    for(unsigned id=0;id<65536;id++) {
        f.sp=id;
        assert(identify_cold(&b,out)==(id==SP_ID?SUPERPIX_140A:UNIDENTIFIED));
    }
    assert(!f.writes);
    puts("PASS  Sensor replies, page restoration, interference, address echoes and dual matches");
}
