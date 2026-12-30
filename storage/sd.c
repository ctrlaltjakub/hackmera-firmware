#include "sd.h"

/* Native SD at 3.3 V. No voltage changes, tuning modes, erase commands,
 * protection changes or assumptions about a brand's nominal capacity. */
enum { VDD_32_34=3u<<20, HIGH_CAPACITY=1u<<30, POWERED=1u<<31,
       R1_ERRORS=0xfff9a008u, READY=1u<<8, TRANSFER=4u<<9, APP=1u<<5 };

static SdResult request(SdCard *c,SdCommand *q) {
    if(!c->bus.present(c->bus.user)) return SD_REMOVED;
    SdResult r=c->bus.send(c->bus.user,q);
    if(!c->bus.present(c->bus.user)) return SD_REMOVED;
    if(r!=SD_OK) return r;
    if((q->reply==ACK_STATUS || q->reply==ACK_BUSY) && (q->words[0]&R1_ERRORS))
        return SD_STATUS;
    return SD_OK;
}
static bool fail(SdCard *c,SdResult r) {
    c->ready=false;
    c->error=r;
    return false;
}
static bool exchange(SdCard *c,SdCommand *q) {
    SdResult r=request(c,q);
    return r==SD_OK || fail(c,r);
}
static bool basic(SdCard *c,unsigned n,u32 arg,SdReply reply) {
    return exchange(c,&(SdCommand){.code=n,.argument=arg,.reply=reply});
}
static bool application(SdCard *c) {
    SdCommand q={.code=55,.argument=c->address,.reply=ACK_STATUS};
    return exchange(c,&q) && ((q.words[0]&APP)!=0 || fail(c,SD_PROTOCOL));
}
static bool wait_transfer(SdCard *c) {
    for(int attempt=0;attempt<1000;attempt++) {
        SdCommand q={.code=13,.argument=c->address,.reply=ACK_STATUS};
        if(!exchange(c,&q)) return false;
        if((q.words[0]&(READY|0x1e00u))==(READY|TRANSFER)) return true;
        if(!c->bus.wait_ms(c->bus.user,1)) return fail(c,SD_IO);
    }
    return fail(c,SD_NOREPLY);
}
static bool read_register(SdCard *c,unsigned code,u32 arg,u32 dest[4]) {
    SdCommand q={.code=code,.argument=arg,.reply=ACK_LONG};
    if(!exchange(c,&q)) return false;
    bytes(dest,q.words,16);
    return true;
}
static bool capacity(SdCard *c) {
    const u32 *r=c->csd;
    unsigned layout=r[0]>>30,read_bits=r[1]>>16&15;
    if(!c->block_address && layout==0 && read_bits>=9 && read_bits<=11) {
        u32 size=((r[1]&1023)<<2)|(r[2]>>30);
        u32 multiplier=(r[2]>>15)&7;
        unsigned shift=read_bits-9+multiplier+2;
        c->sectors=(size+1)<<shift;
        if(c->sectors>4194304u) return false;
    } else if(c->block_address && layout==1 && read_bits==9) {
        u32 units=(r[2]>>16)|((r[1]&63)<<16);
        if(units==0x3fffff) return false;
        c->sectors=(units+1)*1024;
    } else return false;
    c->readonly=(r[3]&0x3000u)!=0;
    /* Decode the CSD transfer rate in default-speed mode. */
    static const u8 mantissa[16]={0,10,12,13,15,20,25,30,35,40,45,50,55,60,70,80};
    static const u32 unit[4]={10000,100000,1000000,10000000};
    unsigned speed=r[0]&255;
    if(speed>=128 || (speed&7)>3 || !mantissa[speed>>3]) return false;
    c->hz=unit[speed&7]*mantissa[speed>>3];
    if(c->hz>25000000u) c->hz=25000000u;
    if(c->hz>c->bus.hz) c->hz=c->bus.hz;
    return c->sectors>0 && c->hz>0;
}
bool sd_start(SdCard *c,SdBus bus) {
    if(!c) return false;
    *c=(SdCard){.bus=bus};
    if(!bus.present || !bus.configure || !bus.wait_ms || !bus.send ||
       (bus.lanes!=1 && bus.lanes!=4) || bus.hz<400000) return fail(c,SD_PROTOCOL);
    if(!bus.present(bus.user)) return fail(c,SD_REMOVED);
    if(!bus.configure(bus.user,400000,1,true)) return fail(c,SD_IO);
    if(!basic(c,0,0,NO_ACK)) return false;
    if(!bus.wait_ms(bus.user,2)) return fail(c,SD_IO);
    SdCommand echo={.code=8,.argument=0x1aa,.reply=ACK_ECHO};
    SdResult first=request(c,&echo);
    bool modern=first==SD_OK;
    /* A v1.x card legitimately stays silent for SEND_IF_COND. A wrong
     * voltage, bad check pattern or response CRC is never a v1 fallback. */
    if(!modern && first!=SD_NOREPLY) return fail(c,first);
    if(modern && (echo.words[0]&4095)!=0x1aa) return fail(c,SD_PROTOCOL);
    u32 power=0;
    for(int i=0;i<151;i++) {
        SdCommand op={.code=41,.argument=VDD_32_34|(modern?HIGH_CAPACITY:0),.reply=ACK_POWER};
        if(!application(c) || !exchange(c,&op)) return false;
        power=op.words[0];
        if(!(power&VDD_32_34)) return fail(c,SD_PROTOCOL);
        if(power&POWERED) break;
        if(!bus.wait_ms(bus.user,10)) return fail(c,SD_IO);
    }
    if(!(power&POWERED)) return fail(c,SD_NOREPLY);
    if(!modern && (power&HIGH_CAPACITY)) return fail(c,SD_PROTOCOL);
    c->block_address=(power&HIGH_CAPACITY)!=0;
    if(!read_register(c,2,0,c->id)) return false;
    SdCommand rca={.code=3,.reply=ACK_RCA};
    if(!exchange(c,&rca)) return false;
    c->address=rca.words[0]&0xffff0000u;
    if(!c->address || (rca.words[0]&0xe000)) return fail(c,SD_STATUS);
    if(!read_register(c,9,c->address,c->csd)) return false;
    if(!capacity(c)) return fail(c,SD_PROTOCOL);
    if(!basic(c,7,c->address,ACK_BUSY) || !wait_transfer(c)) return false;
    if(!c->block_address && !basic(c,16,512,ACK_STATUS)) return false;
    if(bus.lanes==4) {
        u8 scr[8]={0};
        SdCommand q={.code=51,.reply=ACK_STATUS,.read=scr,.bytes=8};
        if(!application(c) || !exchange(c,&q)) return false;
        if((scr[0]&0xf0) || !(scr[1]&1)) return fail(c,SD_PROTOCOL);
        if(scr[1]&4) {
            if(!application(c) || !basic(c,6,2,ACK_STATUS)) return false;
            c->wide=true;
        }
    }
    if(!bus.configure(bus.user,c->hz,c->wide?4:1,false)) return fail(c,SD_IO);
    if(!wait_transfer(c)) return false;
    return c->ready=true;
}
static bool inserted(void *p) {
    SdCard *c=p;
    return c && c->ready && (c->bus.present(c->bus.user) || fail(c,SD_REMOVED));
}
static bool sync_card(void *p) { return inserted(p) && wait_transfer(p); }
static bool transfer(SdCard *c,u32 first,u8 *read,const u8 *write,u32 count) {
    if(!inserted(c) || !count || count>0x7fffffu || first>=c->sectors ||
       count>c->sectors-first || (!read && !write) || (write && c->readonly)) return false;
    while(count--) {
        /* Use independent commands until multi-block stop and error paths
         * are exercised on the controller. Never retry a failed write. */
        SdCommand q={.code=write?24:17,.argument=c->block_address?first:first*512,
            .reply=ACK_STATUS,.read=read,.write=write,.bytes=512};
        if(!exchange(c,&q)) return false;
        if(write) {
            if(!wait_transfer(c)) return false;
            write+=512;
        } else read+=512;
        first++;
    }
    return true;
}
static bool read_blocks(void *p,u32 at,void *dst,u32 count) { return transfer(p,at,dst,NULL,count); }
#ifndef MINI_RESCUE_TEST
static bool write_blocks(void *p,u32 at,const void *src,u32 count) { return transfer(p,at,NULL,src,count); }
#endif
Blocks sd_device(SdCard *c) {
    if(!inserted(c)) return (Blocks){0};
#ifdef MINI_RESCUE_TEST
    return (Blocks){c,c->sectors,inserted,read_blocks,NULL,sync_card};
#else
    return (Blocks){c,c->sectors,inserted,read_blocks,c->readonly?NULL:write_blocks,sync_card};
#endif
}
