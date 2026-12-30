/* Lab only. Run after the board-specific power/clock checks, outside IRQ
 * context. Sample a fixed list of already characterized registers. Avoid
 * FIFOs, time of day, card identity, memory contents and command strobes. */
#include "profile.h"

static void take(u8 *p,u32 address) {
    u32 value=*(volatile const u32 *)(uintptr_t)address;
    store32(p,value);
}
bool profile_sample(u8 *report,unsigned n,u32 ticks) {
    if(!report || n>=SAMPLE_COUNT) return false;
    u8 *p=report+FIRST_SAMPLE+SAMPLE_BYTES*n;
    store32(p,ticks);
    take(p+4,0xc0020070);
    take(p+8,0xc0020060);
    take(p+12,0xc0250018);
    static const u8 pmu[]={8,12,16,20,32,40,80,88,92,100,104,172,224};
    for(unsigned i=0;i<sizeof pmu;i++) take(p+16+4*i,0xd0000000+pmu[i]);
    for(unsigned bank=0;bank<4;bank++) for(unsigned reg=0;reg<5;reg++)
        take(p+68+20*bank+4*reg,0xc0000000+32*bank+4*reg);
    static const u8 panel[]={0,4,12,20};
    for(unsigned i=0;i<sizeof panel;i++) take(p+148+4*i,0xc0090000+panel[i]);
    take(p+164,0xc00d0000);
    take(p+168,0xc00d0004);
    take(p+172,0xc00d0018);
    static const u8 flash[]={0,4,8,44};
    for(unsigned i=0;i<sizeof flash;i++) take(p+176+4*i,0xc0010000+flash[i]);
    return true;
}
