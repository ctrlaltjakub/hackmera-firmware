#include "gp_sd.h"

/* GPCV2247F candidate polling port. The two register banks are selected
 * explicitly by the board. No probing or touching an already mounted card. */
enum {
    TX=0, RX=1, COMMAND=2, ARGUMENT=3, RESPONSE=4, STATUS=5, CONTROL=6, INTERRUPT=7,
    ACTIVE=1, PROGRAMMING=2, COMMAND_END=4, DATA_END=8,
    INDEX_ERROR=16, REPLY_CRC=32, RESPONSE_FULL=64, RECEIVE=128, BUFFER_EMPTY=256,
    TIMEOUT=512, DATA_CRC=1024, RUN=128, PAYLOAD=256, SEND_DATA=512, INIT_CLOCKS=2048,
    USE_FOUR=256, ENABLE=2048
};
typedef volatile u32 *Registers;
static Registers regs(GpSlot *s) {
    return (Registers)(uintptr_t)(0xc0250000u+s->channel*0x10000u);
}
static bool inserted(void *p) {
    GpSlot *s=p;
    return s->inserted(s->user);
}
static bool delay_ms(void *p,unsigned duration) {
    GpSlot *s=p;
    u32 start=s->ticks_us(s->user),prior=start,flat=0;
    for(unsigned n=0;n<2000000;n++) {
        u32 tick=s->ticks_us(s->user);
        if(tick-prior>100000u) return false;
        if(tick-start>=duration*1000u) return true;
        if(!(n&63u) && !inserted(s)) return false;
        flat=tick==prior?flat+1:0;
        if(flat>=1024) return false;
        prior=tick;
    }
    return false;
}
static SdResult wait_for(GpSlot *s,u32 mask,bool high,u32 limit,bool errors) {
    Registers r=regs(s);
    u32 start=s->ticks_us(s->user);
    for(u32 poll=0;poll<12000000u;poll++) {
        u32 status=r[STATUS];
        if(errors) {
            if(status&TIMEOUT) return SD_NOREPLY;
            if(status&(REPLY_CRC|DATA_CRC)) return SD_CRC;
            if(status&INDEX_ERROR) return SD_STATUS;
        }
        if(((status&mask)!=0)==high) return SD_OK;
        if(!(poll&31u)) {
            if(!inserted(s)) return SD_REMOVED;
            if(s->ticks_us(s->user)-start>=limit) return SD_NOREPLY;
        }
    }
    return SD_IO;
}
static bool configure(void *p,u32 hz,unsigned lanes,bool startup) {
    GpSlot *s=p;
    Registers r=regs(s);
    if(!inserted(s) || hz<100000 || hz>25000000 || (lanes!=1 && lanes!=4)) return false;
    /* At first entry we do not own any in-flight operation. Even clearing
     * an interrupt or issuing startup clocks would disturb the prior user.
     * A later speed change belongs to this driver's completed negotiation. */
    if(startup) {
        if((r[CONTROL]&ENABLE) ||
           (r[STATUS]&(ACTIVE|PROGRAMMING|RESPONSE_FULL|RECEIVE))) return false;
    } else if(wait_for(s,ACTIVE|PROGRAMMING,false,100000,false)!=SD_OK) return false;
    u32 divider=(s->clock_hz+2*hz-1)/(2*hz);
    if(!divider || divider>256) return false;
    r[INTERRUPT]=0;
    r[STATUS]=0xffff;
    r[CONTROL]=(512u<<16)|ENABLE|(lanes==4?USE_FOUR:0)|(divider-1);
    if(startup) {
        if(!delay_ms(s,2)) return false;
        r[COMMAND]=INIT_CLOCKS;
        if(!delay_ms(s,1)) return false;
        if(wait_for(s,ACTIVE,false,50000,true)!=SD_OK) return false;
    }
    return true;
}
static SdResult packet(void *p,SdCommand *q) {
    GpSlot *s=p;
    Registers r=regs(s);
    static const u8 types[]={0,1,7,2,3,6,1};
#ifdef MINI_RESCUE_TEST
    /* Read-only experiment. Reject any transmit path at the last boundary. */
    if(q->write || q->code==24 || q->code==25) return SD_PROTECTED;
#endif
    if(q->code>63 || (unsigned)q->reply>ACK_ECHO || (q->bytes && q->bytes!=512 && q->bytes!=8) ||
       (q->bytes && (!!q->read==!!q->write))) return SD_PROTOCOL;
    SdResult result=wait_for(s,ACTIVE|PROGRAMMING,false,750000,false);
    if(result!=SD_OK) return result;
    u32 command=(u32)types[q->reply]<<12|RUN|q->code;
    if(q->bytes) {
        r[CONTROL]=(r[CONTROL]&0xffffu)|(q->bytes<<16);
        command|=PAYLOAD|(q->write?SEND_DATA:0);
    }
    r[STATUS]=0xffff;
    r[ARGUMENT]=q->argument;
    r[COMMAND]=command;
    unsigned n=q->reply==ACK_LONG?4:q->reply==NO_ACK?0:1;
    for(unsigned i=0;i<n;i++) {
        result=wait_for(s,RESPONSE_FULL,true,100000,true);
        if(result!=SD_OK) return result;
        q->words[i]=r[RESPONSE];
    }
    if(!n) return wait_for(s,ACTIVE,false,100000,true);
    if(q->bytes) {
        for(u32 pos=0;pos<q->bytes;pos+=4) {
#if !defined(MINI_RESCUE_TEST) && !defined(MINI_CARD_TRIAL)
            /* A full allocation scan consumes millions of words. When a
             * read word is already available, check the same status sample
             * for errors and take it without starting a polling deadline.
             * Keep the fixed one-line loader and all writes unchanged. */
            if(q->read) {
                u32 status=r[STATUS];
                if(status&TIMEOUT) return SD_NOREPLY;
                if(status&(REPLY_CRC|DATA_CRC)) return SD_CRC;
                if(status&INDEX_ERROR) return SD_STATUS;
                if(status&RECEIVE) {
                    store32(q->read+pos,r[RX]);
                    continue;
                }
            }
#endif
            result=wait_for(s,q->write?BUFFER_EMPTY:RECEIVE,true,250000,true);
            if(result!=SD_OK) return result;
            if(q->write) r[TX]=read32(q->write+pos);
            else store32(q->read+pos,r[RX]);
        }
        result=wait_for(s,DATA_END,true,500000,true);
        if(result!=SD_OK) return result;
        /* A sector can finish before the receive buffer drains. Keep
         * observing errors until the last word has cleared. Do not clear
         * STATUS for a new command while the previous read is unresolved. */
        if(q->read && q->bytes==512) {
            result=wait_for(s,BUFFER_EMPTY,true,100000,true);
            if(result!=SD_OK) return result;
        }
    }
    return wait_for(s,ACTIVE|PROGRAMMING,false,750000,true);
}
SdBus gp_sd(GpSlot *slot,unsigned wires,u32 rate) {
    if(!slot || !slot->inserted || !slot->ticks_us || slot->channel>1 ||
       slot->clock_hz<1000000u || slot->clock_hz>200000000u) return (SdBus){0};
    return (SdBus){slot,inserted,configure,delay_ms,packet,wires,rate};
}
bool gp_sd_end(GpSlot *s,SdCard *c) {
    if(!s || !c || !c->ready || c->bus.user!=s || c->bus.send!=packet ||
       s->channel>1 || !inserted(s) || !c->hz || c->hz>25000000u) return false;
    Registers r=regs(s);
    u32 divider=(s->clock_hz+2*c->hz-1)/(2*c->hz);
    u32 expected=(512u<<16)|ENABLE|(c->wide?USE_FOUR:0)|(divider-1);
    if(!divider || divider>256 || r[CONTROL]!=expected || r[INTERRUPT] ||
       (r[STATUS]&(ACTIVE|PROGRAMMING|RESPONSE_FULL|RECEIVE|TIMEOUT|INDEX_ERROR|
                   REPLY_CRC|DATA_CRC))) return false;
    c->ready=false;
    r[CONTROL]=expected&~ENABLE;
    return r[CONTROL]==(expected&~ENABLE);
}
