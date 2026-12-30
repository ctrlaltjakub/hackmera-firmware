#include "gp_sd.h"
static u32 tick;
static unsigned failure;
static u32 timer(void *user) { (void)user;
    if(failure==1 || (failure==2 && tick>=3200)) return tick;
    tick+=17; return tick; }
static bool card_present(void *user) { (void)user; return true; }
u32 exercise_arm(u32 channel,u32 sectors,u32 fault) {
    failure=fault;
    GpSlot slot={0,timer,card_present,144000000,channel};
    SdCard card;
    if(!sd_start(&card,gp_sd(&slot,4,12000000))) return 100+card.error;
    Blocks b=sd_device(&card);
    if(b.count!=sectors) return 2;
    u8 p[1024],back[1024];
    for(int i=0;i<1024;i++) p[i]=(u8)(i*13+i/512);
    if(!b.write || !b.write(b.user,sectors-2,p,2)) return 3;
    if(!b.sync(b.user)) return 4;
    u32 before=tick;
    if(!b.read(b.user,sectors-2,back,2)) return 5;
    /* The fixture supplies data immediately except for bounded waits.
     * Two sectors must not start 256 individual word deadlines. */
    if(tick-before>32*17) return 7;
    return same(p,back,1024)?0x484d5041:6;
}
