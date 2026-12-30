/* Read a powered panel before the board switches the pins to the SPI engine.
 * The board must grant exclusive GPIO mode and a running fine counter.
 * This module never changes panel reset, voltages or configuration. */
#include "gp_panel.h"

enum { INPUT, LATCH, OUTPUT, ATTRIBUTE };
enum { RESET=8, DATA=16, CS=1<<10, CLOCK=1<<11, SDA=1<<12, PINS=CS|CLOCK|SDA };
static volatile u32 *const dc=(volatile u32 *)(uintptr_t)0xc0000020;
static volatile u32 *const io=(volatile u32 *)(uintptr_t)0xc0000060;
static volatile const u32 *const timer=(volatile const u32 *)(uintptr_t)0xc0020060;

static bool wait_edge(void) {
    u16 start=timer[4];
    for(unsigned n=0;n<1024;n++) {
        unsigned elapsed=(u16)(timer[4]-start);
        if(elapsed>=2) return elapsed<0x8000 && timer[0]==0xa061;
    }
    return false;
}
static void phase(unsigned data) {
    if((dc[LATCH]&DATA)!=data) dc[LATCH]=(dc[LATCH]&~DATA)|data;
}
static u32 identify(void) {
    u32 original=io[LATCH],was_data=dc[LATCH]&DATA;
    u32 result=0;
    phase(0);
    io[LATCH]&=~CS;
    if(!wait_edge()) goto done;
    /* RDDID. Send command 04 most significant bit first. */
    for(unsigned bit=128;bit;bit>>=1) {
        io[LATCH]=(io[LATCH]&~(CLOCK|SDA))|((4&bit)?SDA:0);
        if(!wait_edge()) goto done;
        io[LATCH]|=CLOCK;
        if(!wait_edge()) goto done;
    }
    /* Release SDA before the first falling edge. The first clock after
     * the command is a turnaround cycle. Sample the next 24 bits. */
    io[ATTRIBUTE]&=~SDA;
    io[OUTPUT]&=~SDA;
    if((io[OUTPUT]|io[ATTRIBUTE])&SDA) goto done;
    phase(DATA);
    u32 reply=0;
    for(unsigned i=0;i<25;i++) {
        io[LATCH]&=~CLOCK;
        if(!wait_edge()) goto done;
        if(i) reply=(reply<<1)|((io[INPUT]&SDA)!=0);
        io[LATCH]|=CLOCK;
        if(!wait_edge()) goto done;
    }
    result=reply;
done:
    /* Deselect before driving the shared wire on both success and timeout. */
    io[LATCH]|=CS;
    if(!wait_edge()) result=0;
    io[LATCH]=original;
    io[ATTRIBUTE]|=SDA;
    io[OUTPUT]|=SDA;
    phase(was_data);
    if(io[LATCH]!=original || !(io[OUTPUT]&io[ATTRIBUTE]&SDA) ||
       (dc[LATCH]&(RESET|DATA))!=(RESET|was_data)) return 0;
    return result;
}
u32 gp_panel_read_id(bool exclusive) {
    if(!exclusive || timer[0]!=0xa061 || (io[LATCH]&(CS|CLOCK))!=(CS|CLOCK) ||
       (io[OUTPUT]&io[ATTRIBUTE]&PINS)!=PINS ||
       (dc[OUTPUT]&dc[ATTRIBUTE]&(DATA|RESET))!=(DATA|RESET) ||
       !(dc[LATCH]&RESET) || !wait_edge()) return 0;
    u32 first=identify();
    if(!first || first==0xffffff || identify()!=first || identify()!=first) return 0;
    return first;
}
