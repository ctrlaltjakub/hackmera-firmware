/* Card-only signed test stage. Return to the fixed parent only after a
 * clean third run or a declined volume with no outstanding work. Leave
 * low vectors, clock selector, IRQ stack, interrupt routes and internal
 * flash alone. No USB driver or external requests. */
#include "minimal.h"
#include "early.h"
#include "gp_tick.h"
#include "gp_watchdog.h"
#ifdef MINI_SURVEY_TEST
#include "survey.h"
#endif
#if !defined(MINI_CHAIN_TEST) || !defined(MINI_BATTERY_TEST) || defined(MINI_USB_TEST)
#error "Only for the card-only rehearsal"
#endif

enum { CONTACTS=63, ROUTE=3u<<21, ENABLE=2048, BUSY=1|2|64|128 };
static volatile const u32 *const sys=(volatile const u32 *)0xd0000000;
static volatile u32 *const sd=(volatile u32 *)0xc0250000;
static volatile u32 *const pins=(volatile u32 *)0xc0000040;
static volatile u32 *const route=(volatile u32 *)0xc0000108;

/* Only the working variables in BSS are cleared on each branch back to
 * the stage. Preserve the borrowed contact state in initialized data. */
typedef struct {
    u32 attempt,pull,attribute,mux,control,check;
} Saved;
static Saved saved={.attempt=1};
extern void chain_restore(u32 result,u32 tail,u32 mark) __attribute__((noreturn));

static bool idle(void) {
    /* Both 0x21 and 0x20 were observed on battery. Only the original
     * power-on gate requires 0x21. Neither value has the USB bit set. */
    u32 supply=sys[0x68/4];
#ifdef MINI_SURVEY_TEST
    if(survey_connected()) {
        if(supply!=0x24 || saved.attempt!=3) return false;
    } else
#endif
    if((supply&~1u)!=0x20) return false;
    return sys[4]==0xffff && sys[0x5c/4]==0x8c1d &&
           sys[0x28/4]==0x8005 && !(sd[6]&ENABLE) && !(sd[5]&BUSY) &&
           !sd[7] && !(pins[2]&CONTACTS) &&
           *(volatile const u32 *)0xd0100038==1 &&
           !*(volatile const u32 *)0xc0020060;
}
static u32 snapshot(void) {
    return fingerprint((const u8 *)&saved,offsetof(Saved,check));
}
static bool active_route(void) {
    return pins[1]==((saved.pull&~CONTACTS)|0x3d) &&
           pins[3]==((saved.attribute&~CONTACTS)|2) &&
           *route==(saved.mux|ROUTE);
}
bool early_model(u32 clock,u32 mode) {
    if(clock!=0x8c1d || mode!=0x8005 || !idle() ||
       *(volatile const u32 *)0xff000000) return false;
    const volatile u32 *dma=(const volatile u32 *)0xd0300000;
    for(unsigned i=0;i<4;i++) if(dma[16*i]) return false;
    if(saved.attempt==1) {
        saved.pull=pins[1];
        saved.attribute=pins[3];
        saved.mux=*route;
        saved.control=sd[6];
        /* The first stage disabled its 512-byte, one-line session. */
        if(saved.control!=0x020000b3u || ((saved.mux&ROUTE) && !active_route())) return false;
        saved.check=snapshot();
        pins[3]=(saved.attribute&~CONTACTS)|2;
        pins[1]=(saved.pull&~CONTACTS)|0x3d;
        *route=saved.mux|ROUTE;
    }
    return (saved.attempt>=1 && saved.attempt<=3) && saved.check==snapshot() &&
           active_route() && gp_watchdog_checkpoint();
}

static bool hand_back(u32 result,u32 position,u32 detail) {
    if(!idle() || saved.check!=snapshot() || !active_route()) return false;
    sd[6]=saved.control;
    *route=saved.mux;
    pins[1]=saved.pull;
    pins[3]=saved.attribute;
    if(!idle() || sd[6]!=saved.control || pins[1]!=saved.pull ||
       pins[3]!=saved.attribute || *route!=saved.mux) return false;
    chain_restore(result,position,detail);
}

/* Only after a successful mount and release, before any journal write
 * on this start. Never claim a trial succeeded on an inconsistent card. */
void declined_volume(bool readonly,bool needs_check) {
    u32 reason=(readonly?1u:0u)|(needs_check?2u:0u);
    if(reason && saved.attempt>=1 && saved.attempt<=3 &&
       gp_watchdog_checkpoint() && gp_fine_end())
        (void)hand_back(0x014d,saved.attempt,reason);
}

bool next_start(const Mini *m,unsigned tail) {
    /* Only first build, one unconfirmed trial and fallback may complete.
     * Each must extend the same journal before giving up its timer. */
    unsigned turn=saved.attempt;
    if(turn<1 || turn>3 || saved.check!=snapshot() || !active_route()) return false;
    bool first=turn==1;
    unsigned n=first?6:4,build=turn==2?2:1;
    if(m->count!=n || tail!=18+4*(turn-1) || m->clock!=0x8c1d || m->watchdog!=0x8005)
        return false;
    u8 report[6*MINI_RECORD];
    for(unsigned i=0;i<n*MINI_RECORD;i++) report[i]=m->report[i];
    for(unsigned i=0;i<n;i++) {
        const u8 *p=report+i*MINI_RECORD;
        unsigned expected=(i==1 || i==4)?PROGRESS:FW_OK;
        if(!same(p,"HMB1",4) || p[4]!=i+1 || p[5]!=expected ||
           read32(p+8)!=m->clock || read32(p+12)!=m->watchdog ||
           read32(p+24)!=i+1 || read32(p+28)!=fingerprint(p,28)) return false;
        if(i==2 || i==3) {
            if(p[6]!=build-1 || p[7]!=(build==2?2:0) ||
               read32(p+16)!=build || read32(p+20)!=(i==3?build:0)) return false;
        }
    }
    if(!gp_watchdog_checkpoint() || !gp_fine_end() || !idle()) return false;
    if(turn<3) {
        saved.attempt++;
        saved.check=snapshot();
        return true;
    }
    return hand_back(0x000e034a,tail,fingerprint(report,n*MINI_RECORD));
}
