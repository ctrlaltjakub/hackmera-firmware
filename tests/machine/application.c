/* End-to-end reset target. The test supplies an already running oscillator,
 * an initialized sensor and LCD, a synthetic frame and erased memory.
 * No writable interface to the physical program chip is linked here. */
#include "profile.h"
#include "runtime.h"
#include "gp_clock.h"
#include "gp_capture.h"
#include "gp_inputs.h"
#include "gp_panel.h"
#include "gp_sensor.h"
#include "gp_timer.h"
#include "gp_tick.h"
#include "gp_watchdog.h"

static Runtime unit;
static volatile u32 ticks;
static GpTimer timer;
static GpWire wire={144000000,true,false,false};
static GpClock clock_port={&timer,gp_micros,false};
static bool display_failed,painted;
static u16 last[LCD_W*LCD_H];
static u32 exposures;
static volatile bool interrupt_failed;
static void tick(void) {
    if(gp_tick_accept()) ++ticks;
    else {
        gp_tick_block();
        interrupt_failed=true;
    }
}
static const volatile Handoff *handoff;
static bool qualified(void) {
    return handoff && handoff->abi==BOOT_ABI && handoff->loader.trust.qualified &&
           test_hardware(handoff->loader.trust.hardware) && !handoff->running.trial;
}
static GpCapture receiver;
static const u8 *frame;
static bool owns_stream(void *ctx) {
    return ctx==&timer && timer.valid && qualified() && !interrupt_failed && !display_failed;
}
static bool first(void *ctx,SensorKind kind) {
    receiver=(GpCapture){ctx,gp_millis,owns_stream,kind,0,false};
    return gp_receive(&receiver,&frame)==GP_CAPTURE_OK;
}
static const u8 *expose(void *ctx,bool fire,u8 *data) {
    (void)fire;(void)data;
    if(ctx!=receiver.user || gp_receive(&receiver,&frame)!=GP_CAPTURE_OK) {
        /* Do not turn a discarded buffer into a preview or a second exposure. */
        unit.camera.sensor_ready=false;
        unit.have_frame=unit.view_ok=false;
        return NULL;
    }
    ++exposures;
    return frame;
}
static void present(void *ctx,const u16 *px) {
    (void)ctx;
    if(display_failed || (painted && same(px,last,sizeof last))) return;
    GpPanel panel={MODEL_PANEL,CCW,true};
    if(!qualified() || gp_present(panel,px)!=DISPLAY_OK || (!painted && !gp_panel_show(panel))) {
        display_failed=true;
        return;
    }
    bytes(last,px,sizeof last);
    painted=true;
}
/* Virtual photo slots are outside the application. Model one-way writes. */
enum { SLOT=256*1024 };
static u8 *const media=(u8 *)(uintptr_t)0x500000;
static bool get(void *ctx,unsigned i,u32 off,void *dst,u32 n) {
    (void)ctx;
    if(i>1 || off>=SLOT || n>SLOT-off) return false;
    bytes(dst,media+i*SLOT+off,n);
    return true;
}
static bool put(void *ctx,unsigned i,u32 off,const void *src,u32 n) {
    (void)ctx;
    if(i>1 || off>=SLOT || n>SLOT-off || !n || n>256-off%256) return false;
    u8 *p=media+i*SLOT+off;
    for(u32 j=0;j<n;j++) if(p[j]!=255) return false;
    bytes(p,src,n);
    return true;
}
static bool erase(void *ctx,unsigned i) {
    (void)ctx;
    if(i>1) return false;
    for(unsigned j=0;j<SLOT;j++) media[i*SLOT+j]=255;
    return true;
}

typedef struct {
    u32 tick,ms,mode,menu,photos,shots,sensor,frame,clock,display;
    const u16 *lcd;
} Observed;
volatile Observed observed;
__attribute__((noinline)) bool wait_tick(u32 previous) {
    return gp_tick_wait(&ticks,previous);
}
extern u8 __image_end[],application_entry[];
void application_main(const Handoff *h) {
    handoff=h;
    if(!qualified() || !h->irq || *h->irq ||
       h->running.release.bytes!=(uintptr_t)__image_end-(uintptr_t)application_entry) return;
    /* The model supplies the analog configuration and serial routing. */
    if(!gp_watchdog_checkpoint() || !gp_panel_wake((GpPanel){MODEL_PANEL,CCW,true},true) ||
       !gp_watchdog_checkpoint() || !gp_timer_start(&timer,&ticks)) return;
    *h->irq=tick;
    if(!gp_tick_begin()) return;
    interrupts_on();
    Board board={.user=&timer,.rtc=gp_clock(&clock_port,2025),.milliseconds=gp_millis,
        .pocket={NULL,SLOT,get,put,erase},.sensor=gp_sensor(&wire),
        .start=first,.expose=expose,.display=present,
        .info={.major=h->running.release.major,.build=h->running.release.build,
               .board=MODEL_BOARD,.confirmed_boot=true}};
    runtime_start(&unit,board,NULL,2);
    if(!painted || unit.camera.mode!=SPLASH || !gp_watchdog_checkpoint()) return;
    u32 serviced=0;
    Camera *c=&unit.camera;
    for(;;) {
        u32 current=ticks;
        if(!gp_timer_sample(&timer) || display_failed || interrupt_failed || !qualified()) return;
        /* Require foreground progress. A ticking interrupt alone does
         * not demonstrate that the camera can still service controls. */
        if(current-serviced>=10) {
            if(!gp_watchdog_checkpoint()) {
                gp_tick_block();
                return;
            }
            serviced=current;
        }
        observed=(Observed){current,timer.ms,c->mode,c->menu,c->media_count,exposures,
            unit.board.info.sensor,unit.serial,c->now.year,painted,unit.lcd};
        if(!wait_tick(current) || interrupt_failed) {
            gp_tick_block();
            return;
        }
        runtime_step(&unit,gp_inputs().buttons,2);
        if(c->mode==PHOTO && frame && (!unit.have_frame || unit.serial!=receiver.serial)) {
            LiveFrame live={frame,SENSOR_BYTES,receiver.serial,
                {41667,800,4,8,128,50},{200,16},true};
            ReadingPlan plan;
            if(!runtime_raw(&unit,live,&plan)) return;
        }
    }
}
