/* Synthetic cold board only. Group C routes and the three gate bits are
 * hypotheses tested in isolation. Never run this alongside another stack
 * or include it in a camera installer. This is not a DRAM initializer. */
#include "early.h"
#include "gp_initial.h"
#include "gp_watchdog.h"

enum { GPIO=1u<<2, TIMER=1u<<4, CARD=1u<<15, ROUTE=3u<<21, CONTACTS=63 };
static volatile u32 *const gates=(volatile u32 *)0xd0000010;
static volatile u32 *const selector=(volatile u32 *)0xd000005c;
static volatile const u32 *const power=(volatile const u32 *)0xd0000068;
static volatile const u32 *const cache=(volatile const u32 *)0xff000000;
static volatile const u32 *const dma=(volatile const u32 *)0xd0300000;
static volatile u32 *const pins=(volatile u32 *)0xc0000040;
static volatile u32 *const route=(volatile u32 *)0xc0000108;
static volatile const u32 *const sd=(volatile const u32 *)0xc0250000;
extern void prepare_cold(void);

static bool contacts_idle(void) {
    return !(sd[6]&2048) && !(sd[5]&(1|2|64|128)) && !(pins[2]&CONTACTS);
}

/* Only the observed initial profile may request the board's reset
 * sequence. Never repeat the writes when returning from virtual USB. */
static bool reset_idle_channels(void) {
    if(*gates!=0xffff || !contacts_idle()) return false;
#ifdef MINI_CHAIN_TEST
    /* The small loader already performed the measured eight writes.
     * Its timer and SD session must be closed before this handoff. */
    if(*(volatile const u32 *)0xd0100038!=1 ||
       *(volatile const u32 *)0xc0020060 || sd[7]) return false;
#else
    prepare_cold();
#endif
    for(unsigned n=0;n<4096;n++) {
        u32 pending=0;
        for(unsigned i=0;i<4;i++) pending|=dma[16*i];
        if(!pending) return !*cache;
        if(pending&~0x200u) return false;
    }
    return false;
}
static bool apply(volatile u32 *reg,u32 mask,u32 bits) {
    u32 old=*reg;
    u32 target=(old&~mask)|bits;
    if(old!=*reg) return false;
    if(old!=target) *reg=target;
    return *reg==target;
}

bool early_model(u32 clock,u32 mode) {
    /* The later divider used for internal flash is independent of the
     * CPU multiplier. Preserve it across the card-only reset path. */
    u32 target=early_running_clock(clock);
    if(!gp_entry_expected(clock,mode) || (target!=0x8d1d && target!=0x8f1d) ||
       *selector!=clock || *cache || !(*power&32)) return false;
    for(unsigned i=0;i<4;i++) if(dma[16*i]) return false;
    if(clock==0x8c1d && (mode!=0x8005 || !reset_idle_channels())) return false;
    if(!gp_watchdog_checkpoint() || !apply(selector,MODEL_CLOCK_BIT,MODEL_CLOCK_BIT) ||
       !apply(gates,GPIO|TIMER|CARD,GPIO|TIMER|CARD)) return false;
    /* Check for another owner before changing any contact. The model
     * admits either unclaimed lines or this exact warm configuration. */
    if(!contacts_idle()) return false;
    u32 pull=pins[1]&CONTACTS, attr=pins[3]&CONTACTS, mux=*route&ROUTE;
    if(mux || pull || attr) return mux==ROUTE && pull==0x3d && attr==2;
    return apply(&pins[3],CONTACTS,2) && apply(&pins[1],CONTACTS,0x3d) &&
           apply(route,ROUTE,ROUTE);
}
