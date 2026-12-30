#include "media.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static u8 raw[SENSOR_BYTES],gp[960*720*3/2];
static Scratch scratch;
static bool put(void *f,const void *p,u32 n) { return fwrite(p,1,n,f)==n; }
static bool discard(void *f,const void *p,u32 n) {
    (void)f; (void)p; (void)n;
    return false;
}
static Stream file(const char *name) {
    FILE *f=fopen(name,"wb");
    assert(f);
    return (Stream){.context=f,.write=put};
}
static u32 done(Stream f) {
    long n=ftell(f.context);
    assert(n>0 && !fclose(f.context));
    return (u32)n;
}
static unsigned sample(int x,int y) {
    int col=x/160;
    const unsigned colors[][3]={
        {135,105,154},{700,120,75},{920,620,130},{660,55,147},
        {160,600,370},{65,178,816},{270,170,690},{900,890,850}
    };
    int channel=y&1?x&1?0:1:x&1?1:2;
    if(y<360) return 22+colors[col][channel]*(y+360)/720;
    if(y<480) return (x*1023)/1280;
    int period=2+2*((y-480)/40);
    return (x/period+y/period)%2?710:55;
}
static void sensor(void) {
    u8 *p=raw;
    for(int y=0;y<RAW_HEIGHT;y++) for(int x=0;x<RAW_WIDTH;x+=4) {
        u32 a=sample(x,y),b=sample(x+1,y),c=sample(x+2,y),d=sample(x+3,y);
        *p++=a;
        *p++=(a>>8)|(b<<2);
        *p++=(b>>6)|(c<<4);
        *p++=(c>>4)|(d<<6);
        *p++=d>>2;
    }
}
int main(void) {
    Camera camera;
    camera_init(&camera);
    u8 cfg[CFG_V2];
    FILE *f=fopen("tests/data/v2.hmf","rb");
    assert(f && fread(cfg,1,sizeof cfg,f)==sizeof cfg);
    fclose(f);
    assert(settings_import(&camera.settings,cfg,sizeof cfg));
    camera.card=true;
    camera.battery=2;
    camera.now=(Clock){2026,12,28,21,30,51};
    camera.settings.prefs.photo_stamp=STAMP_TIME;
    camera.settings.prefs.flash=FLASH_AUTO;
    sensor();
    Shot shot;
    u32 outputs[14];
    for(int i=0;i<14;i++) {
        shutter(&shot,&camera,8,false);
        assert(!shot.flash && shot.raw && shot.width==(i==0 || i>=12?960:800));
        assert(develop(&shot,raw,gp,&scratch));
        outputs[i]=fingerprint(gp,shot.width*shot.width*9/8);
        for(int k=0;k<i;k++) assert(outputs[i]!=outputs[k]);
        char name[32];
        snprintf(name,sizeof name,"build/PICT%04d.JPG",i);
        Stream out=file(name);
        assert(write_jpeg(out,&shot,gp,shot.width,3*shot.width/4,1440,1080));
        u32 size=done(out);
        u8 meta[100];
        record(meta,&shot,size,2340);
        snprintf(name,sizeof name,"build/PICT%04d.HMR",i);
        out=file(name);
        assert(put(out.context,meta,sizeof meta));
        done(out);
        if(i==0 || i==13) {
            snprintf(name,sizeof name,"build/PICT%04d.DNG",i);
            out=file(name);
            assert(write_dng(out,&shot,raw));
            u32 n=done(out);
            u8 header[DNG_HEADER];
            FILE *d=fopen(name,"rb");
            assert(d && fread(header,1,sizeof header,d)==sizeof header);
            assert(matching_raw(meta,size,header,n));
            assert(!matching_raw(meta,size-1,header,n) && !matching_raw(meta,size,header,n-1));
            header[530]^=1;
            assert(!matching_raw(meta,size,header,n));
            for(int y=0;y<720;y++) for(int x=0;x<1280;x++) {
                int lo=fgetc(d),hi=fgetc(d);
                assert(lo>=0 && hi>=0 && sample(x,y)==(unsigned)(lo+256*hi));
            }
            assert(fgetc(d)==EOF); fclose(d);
        }
        step_film(&camera.settings,1);
    }
    shutter(&shot,&camera,8,true);
    assert(shot.flash);
    Stream broken={.write=discard};
    assert(!write_jpeg(broken,&shot,gp,960,720,1440,1080));
    assert(!write_dng(broken,&shot,raw));
    puts("PASS  All photo modes, two paired single-frame saves, exact DNG samples and short writes");
    return 0;
}
