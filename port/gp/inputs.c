#include "gp_inputs.h"

typedef volatile const u32 *Input;
static Input const switches=(Input)(uintptr_t)0xc0000000;
static Input const power=(Input)(uintptr_t)0xd0000068;
static volatile u32 *const adc=(volatile u32 *)(uintptr_t)0xc00d0000;

GpInputs gp_inputs(void) {
    u32 pm=*power;
    u32 low=~switches[0];
    u32 high=~switches[16];
    unsigned pressed=0;
    if(pm&1) pressed|=1u<<POWER;
    if(low&(1u<<2)) pressed|=1u<<PLAY;
    if(low&(1u<<3)) pressed|=1u<<DOWN;
    if(low&(1u<<4)) pressed|=1u<<UP;
    if(high&(1u<<7)) pressed|=1u<<SHUTTER;
    return (GpInputs){pressed,(pm&4u)!=0};
}

int gp_read_battery(bool owned) {
    if(!owned || !(adc[0]&0x8000u) || !(adc[6]&1u)) return -1;
    const unsigned done=1u<<15;
    u32 port=adc[1];
    if(port&(done|7u)) return -1;
    adc[1]=port|0x70u;
    for(unsigned wait=0;wait<100000u;wait++) {
        u32 status=adc[1];
        if(!(status&done)) continue;
        adc[1]=status;
        unsigned data=adc[2];
        if((status&7u) || data>0xffffu) return -1;
        return data>>4;
    }
    return -1;
}

/* Four distinct observations. Never label a missing reading as full. A
 * charging flag alone says nothing about whether an update can finish. */
int gp_gauge(Gauge *g,int reading,u32 ms) {
    if(g->count && ms-g->last>1700) clear(g,sizeof *g);
    if(reading<=0 || reading>=4095) {
        clear(g,sizeof *g);
        return -1;
    }
    if(!g->count || ms-g->last>=200) {
        g->sample[g->next]=reading;
        g->next=(g->next+1)%4;
        if(g->count<4) ++g->count;
        g->last=ms;
    }
    unsigned mean=0;
    for(unsigned i=0;i<g->count;i++) mean+=g->sample[i];
    mean/=g->count;
    if(reading<=2190 || mean<=2190) return 0;
    if(mean<=2420) return 1;
    return gp_battery_ready(g,ms)?3:2;
}
bool gp_battery_ready(const Gauge *g,u32 ms) {
    if(g->count!=4 || ms-g->last>1500) return false;
    for(unsigned i=0;i<4;i++) if(g->sample[i]<=2600 || g->sample[i]>=4095) return false;
    return true;
}
