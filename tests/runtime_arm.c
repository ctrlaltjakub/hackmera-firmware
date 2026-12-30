/* Bring up a complete runtime against the virtual board. Only sector I/O,
 * the physical wire, oscillator, pins and user input are replaced. */
#include "runtime.h"
#include "gp_clock.h"
#include "gp_ep0.h"
#include "gp_inputs.h"
#include "gp_timer.h"
static GpTimer elapsed;
static u32 reference,detached;
#include "fake_banks.h"
static Choice active;
static const u8 *candidate;

static GpControl pipe;
static Camera webcam;
static Usb preview;

static Runtime unit;
static u32 tick,us,paint;
static bool linked;
static u32 millis(void *ctx) { (void)ctx; return tick; }
static u32 micros(void *ctx) { (void)ctx; return ++us; }
static GpClock hw={NULL,micros,true};
static int read_id(void *ctx,unsigned a,unsigned width,unsigned reg) {
    (void)ctx;
    if(a!=SP_ADDR || width!=8) return -1;
    return reg==0xfd?0:reg==2?0x14:0x0a;
}
static bool start(void *ctx,SensorKind kind) { (void)ctx; return kind==SUPERPIX_140A; }
static const u8 *no_capture(void *ctx,bool fire,u8 *raw) {
    (void)ctx;(void)fire;(void)raw;return NULL;
}
/* Synthetic sunset in camera packing. Repeated BGGR quads avoid using a
 * recorded photograph in a portable integration test. */
static void quad(u8 *p,u32 a,u32 b) {
    u32 pair=a|(b<<10);
    store32(p,pair|(pair<<20));
    p[4]=b>>2;
}
static void sunset(u8 *raw) {
    for(int y=0;y<360;y++) for(int x=0;x<320;x++) {
        int a=x-198,b=y-127;
        unsigned r=100+y*2,g=180+3*y/4,blue=520-y;
        if(4*a*a+b*b<2304) {r=940;g=780;blue=140;}
        if(y>210) {r=184;g=150;blue=321;}
        if(y>210 && ((x^y)%23<5)) {r=460;g=250;blue=190;}
        if(y>295-x/4+(x*19%11) || (x<112 && y>109+x) ||
           (x>226 && y>446-x)) {r=44;g=15;blue=52;}
        u8 *p=raw+3200*y+5*x;
        quad(p,blue,g);
        quad(p+1600,g,r);
    }
}
static const u8 *expose(void *ctx,bool fire,u8 *raw) {
    (void)ctx;(void)fire;
    sunset(raw);
    return raw;
}
static bool test_record(void *ctx,bool enabled) { (void)ctx;(void)enabled;return true; }
static bool usb(void *ctx,Usb *endpoint) { (void)ctx;linked=endpoint!=NULL;return true; }
static void display(void *ctx,const u16 *p) {
    (void)ctx;
    paint=fingerprint((const u8*)p,LCD_W*LCD_H*2);
}
static bool present(void *ctx) { return ctx==&unit; }
#define getsector ((bool (*)(void *,u32,void *,u32))0x7ff100)
#define putsector ((bool (*)(void *,u32,const void *,u32))0x7ff200)
static void step(unsigned keys) { tick+=35; runtime_step(&unit,keys,3); }
static void press(unsigned k) { step(1u<<k);step(1u<<k);step(0);step(0); }
u32 exercise_arm(u32 sectors,const u8 *key,const u8 *old,const u8 *next) {
    Camera *c=&unit.camera;
    Board b={.rtc=gp_clock(&hw,2025),.sensor={.get=read_id},.start=start,.expose=no_capture,
        .display=display,.usb=usb,.milliseconds=millis,.drive={0xffff,0xfffe,100,10,true},
        .info={.major=1,.confirmed_boot=true,.board=1}};
    if(key) {
        model(key,old);
        if(boot_choose(&loader,true,&active)!=FW_OK || active.bank) return 20;
        b.info.board=loader.trust.hardware.board;
        b.info.build=active.release.build;
        b.loader=&loader;
        b.running=&active;
        candidate=next;
    }
    Blocks card={&unit,sectors,present,getsector,putsector,present};
    if(!runtime_start(&unit,b,&card,3) || !c->card || c->media_count!=1 || !paint) return 1;
    tick=800; step(0);
    if(c->mode!=MENU || c->now.year!=2026) return 2;
    press(PLAY);
    if(c->mode!=PHOTO) return 3;
    for(unsigned i=0;i<SENSOR_BYTES;i++) unit.raw[i]=0x55;
    LiveFrame packed={unit.raw,SENSOR_BYTES,1,{41667,800,4,8,128,50},{240,16},true};
    ReadingPlan plan;
    if(!runtime_raw(&unit,packed,&plan) || !unit.view_ok || plan.stats.samples!=2700) return 11;
    if(runtime_raw(&unit,packed,&plan) || plan.change) return 12;
    u8 *frame=unit.gp;
    for(unsigned i=0;i<PREVIEW_SIZE;i++) frame[i]=128;
    if(!runtime_preview(&unit,frame,false)) return 4;
    step(0);
    press(PLAY);
    if(c->mode!=PLAYBACK || !unit.view_ok || !paint) return 5;
    runtime_attach(&unit,true,true);
    if(!linked || !unit.published || c->mode!=USB_CARD) return 6;
    if(gp_ep0_begin(&pipe,&unit.usb,false) || gp_ep0_event(&pipe,EP_SETUP,0)!=EP_IGNORED ||
       !gp_ep0_begin(&pipe,&unit.usb,true)) return 7;
    return 0x484d5041;
}
#include "codec_arm.h"
u32 control_arm(u32 op,u32 ms) {
    if(!candidate && op>='a' && op<='z') return test_video(op,ms);
    if(op<=EP_RESET) return gp_ep0_event(&pipe,(GpEvent)op,ms);
    if(op=='A') return pipe.device->address;

    if(op=='R' && !candidate) {
        gp_ep0_end(&pipe);
        runtime_attach(&unit,false,true);
        step(0);
        if(unit.camera.mode!=MENU || !storage_local(&unit.media)) return 0;
        unit.board.remote=(UsbIdentity){0xffff,0xfffc,100,10,true};
        unit.board.expose=expose;
        unit.board.video=test_record;
        step(1u<<UP);
        if(remote_requested(&unit)) return 0;
        step(1u<<UP);
        if(!remote_requested(&unit)) return 0;
        runtime_attach(&unit,true,true);
        step(0);step(0);step(0);
        return unit.usb.remote && unit.camera.remote && !unit.camera.menu &&
            storage_local(&unit.media) && linked && !unit.published &&
            gp_ep0_begin(&pipe,&unit.usb,true);
    }
    if(!candidate && op=='J') {
        tick+=ms>>8;
        step(ms&31);
        return unit.camera.mode;
    }
    if(!candidate && op=='B') {
        if(ms>=KEYS) return 0;
        press(ms);
        step(0);
        return unit.camera.mode;
    }
    if(!candidate && op=='F') {
        if(unit.camera.mode==RECORDING) {
            for(unsigned i=0;i<320*240*3/2;i++) unit.gp[i]=128;
            return runtime_video(&unit,unit.gp,320,240);
        }
        sunset(unit.raw);
        LiveFrame packed={unit.raw,SENSOR_BYTES,ms,{41667,800,4,8,128,50},{240,16},true};
        ReadingPlan plan;
        if(!runtime_raw(&unit,packed,&plan)) return 0;
        step(0);
        return unit.view_ok;
    }
    if(op=='L') return (u32)(uintptr_t)unit.lcd;
    if(op=='N') return unit.camera.card && storage_local(&unit.media) ?
        unit.camera.media_count:0xffffffff;
    if(op=='Z' && unit.usb.remote) {
        gp_ep0_end(&pipe);
        runtime_attach(&unit,false,true);
        step(0);
        return !unit.camera.remote && !unit.camera.attached && !unit.usb.camera && !linked &&
            storage_local(&unit.media) && !unit.package_size && !unit.published;
    }
    if(op=='V') {
        camera_init(&webcam);
        webcam.mode=USB_WEBCAM;
        webcam.sensor_ready=webcam.attached=true;
        return usb_begin(&preview,&webcam,NULL,(UsbIdentity){0xffff,0xfffd,100,10,true},true)
               && gp_ep0_begin(&pipe,&preview,true);
    }
    if(op=='D') return gp_ep0_begin(&pipe,&unit.usb,true);
    if(op=='U') {
        /* Only the emulator can use this synthetic staging area. There is
         * no loader or programming function in the virtual board. */
        unit.usb.info.build=1;
        unit.usb.transfer.buffer=unit.jpeg;
        unit.usb.transfer.target=(Hardware){1,0x140a,0x9109,2048};
        return 1;
    }
    if(candidate && op=='H') {
        gp_ep0_end(&pipe);
        runtime_attach(&unit,false,true);
        reference=ms;
        detached=tick;
        return gp_timer_start(&elapsed,&reference) && !linked && !mutations && unit.camera.mode==REVIEW_UPDATE &&
            !unit.camera.choice && unit.package_size==SIZE;
    }
    if(candidate && op=='K') {
        GpInputs input=gp_inputs();
        if(linked || input.external_power || violation) return 0;
        reference=ms;
        tick=detached+gp_millis(&elapsed);
        if(!elapsed.valid) return 0;
        runtime_step(&unit,input.buttons,3);
        Camera *c=&unit.camera;
        return c->mode==RESTART_REQUIRED && mutations && !violation?3:
            c->mode==REVIEW_UPDATE && !mutations?1+c->choice:0;
    }
    if(candidate && op=='C') {
        Choice trial;
        return unit.camera.mode==RESTART_REQUIRED && !unit.package_size &&
            boot_choose(&loader,true,&trial)==FW_OK && trial.bank==1 && trial.trial &&
            boot_load(&loader,&trial,ram,sizeof ram)==FW_OK && same(ram,candidate+256,SIZE-256) &&
            boot_confirm(&loader,&trial,complete)==FW_OK && boot_choose(&loader,true,&trial)==FW_OK &&
            !trial.trial && trial.bank==1 && !violation;
    }
    if(op!='Q') return 0;
    gp_ep0_end(&pipe);
    runtime_attach(&unit,false,true);
    tick+=1500;
    step(0);
    return !linked && unit.camera.mode==MENU && unit.camera.card && unit.camera.media_count==1
           && unit.camera.now.year==unit.media.clock.year;
}
