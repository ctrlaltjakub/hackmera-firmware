/* Independent single-lane, polled reads. No DMA, status changes, erase,
 * write-enable, reset instructions or XIP. See docs/NOR.md. */
#include "gp_nor.h"

static volatile u32 *const sfc=(volatile u32 *)(uintptr_t)0xc0010000;
enum {
    CONTROL=0, COMMAND=1, FORMAT=2, LOW=3, HIGH=4, DATA=6, SEND=7, RECEIVE=8,
    EXTENSION=11, STREAM=12,
    IDLE=1, EMPTY=1<<14, ACK=1<<15, POLLS=10000,
    IDENTIFY=0x9f, STATUS=5, READ=3, PUYA_16=0x856015
};

/* This measured timer advances at about 562.5 kHz. A status sample
 * taken too early can still belong to the previous transfer. */
static volatile const u32 *const timer=(volatile const u32 *)(uintptr_t)0xc0020060;
static bool settle(unsigned ticks) {
    u16 start=timer[4];
    for(unsigned poll=0;poll<2048;poll++) {
        u16 elapsed=(u16)(timer[4]-start);
        if(elapsed>=ticks && elapsed<0x8000) return timer[0]==0xa061;
    }
    return false;
}
static bool wait_for(unsigned mask,unsigned wanted) {
    for(unsigned n=0;n<POLLS;n++) {
        unsigned state=sfc[CONTROL];
        if(state==0xffffffffu) return false;
        if((state&mask)==wanted) return true;
    }
    return false;
}
/* Inputs are internal constants. Only complete aligned pages or one
 * identification/status word. The caller discards the result on timeout. */
static bool receive(unsigned op,unsigned addr,u8 *out) {
    if(timer[0]!=0xa061 || !wait_for(IDLE,IDLE)) return false;
    unsigned config=sfc[CONTROL],opcode=sfc[COMMAND],mode=sfc[FORMAT],ext=sfc[EXTENSION];
    if(config==0xffffffffu || !(config&IDLE) || opcode>65535 || mode>65535 || ext>65535)
        return false;
    unsigned n=op==READ?NOR_PAGE:4;
    sfc[CONTROL]=config|ACK;
    sfc[LOW]=addr&65535;
    sfc[HIGH]=addr>>16;
    sfc[STREAM]=0;
    sfc[EXTENSION]=ext&255;
    sfc[SEND]=0;
    sfc[RECEIVE]=n;
    sfc[FORMAT]=(mode&0x8000)|(op==READ?0x4000:0x5000);
    sfc[CONTROL]=(config&~0x4fcu)|0x100u;
    sfc[COMMAND]=(opcode&~0x23ffu)|op;
    if(!settle(8)) return false;
    for(unsigned i=0;i<n;i+=4) {
        if(!wait_for(IDLE|EMPTY,IDLE)) return false;
        sfc[DATA]=0;
        if(op!=READ && !settle(3)) return false;
        store32(out+i,sfc[DATA]);
    }
    return wait_for(IDLE|EMPTY,IDLE|EMPTY);
}
static bool quiet(void) {
    u8 state[4];
    /* Do not disturb unfinished programming, even if a previous owner
     * only armed a write. Read-only access never clears protection. */
    return receive(STATUS,0,state) && !(state[0]&3);
}
bool gp_nor_begin(GpNor *chip,bool owned) {
    if(!chip) return false;
    *chip=(GpNor){0};
    if(!owned || !quiet()) return false;
    for(unsigned pass=0;pass<3;pass++) {
        u8 id[4];
        if(!receive(IDENTIFY,0,id)) return false;
        unsigned value=(id[0]<<16)|(id[1]<<8)|id[2];
        if(pass && value!=chip->jedec) {
            chip->jedec=0;
            return false;
        }
        chip->jedec=value;
    }
    chip->active=chip->jedec==PUYA_16 && quiet();
    return chip->active;
}
void gp_nor_end(GpNor *chip) {
    if(chip) *chip=(GpNor){0};
}
bool gp_nor_read(GpNor *chip,unsigned offset,void *data,unsigned n) {
    if(!chip || !chip->active || chip->jedec!=PUYA_16 || !data ||
       !n || offset>=NOR_BYTES || n>NOR_BYTES-offset) return false;
    u8 *dest=data;
    unsigned done=0;
    while(done<n) {
        u8 buf[NOR_PAGE];
        unsigned addr=offset+done,skip=addr%NOR_PAGE;
        unsigned count=NOR_PAGE-skip;
        if(count>n-done) count=n-done;
        if(!receive(READ,addr-skip,buf)) {
            gp_nor_end(chip);
            clear(data,n);
            return false;
        }
        bytes(dest+done,buf+skip,count);
        done+=count;
    }
    return true;
}

/* Proposed *new* layout only. The bank reader never addresses the boot
 * area or media. The photo reader never addresses program memory. */
enum { FIRST_BANK=0x40000, FIRST_PHOTO=0x180000, SLOT_BYTES=0x40000 };
_Static_assert(FIRST_BANK+2*FW_BANK_BYTES<=FIRST_PHOTO,"Bank overlap");
_Static_assert(FIRST_PHOTO+2*SLOT_BYTES==NOR_BYTES,"Storage bounds");
static bool portion(void *ctx,unsigned first,unsigned size,unsigned i,unsigned offset,
                    void *out,unsigned n) {
    return i<2 && offset<size && n<=size-offset &&
        gp_nor_read(ctx,first+i*size+offset,out,n);
}
static bool application(void *ctx,unsigned i,u32 offset,void *out,u32 n) {
    return portion(ctx,FIRST_BANK,FW_BANK_BYTES,i,offset,out,n);
}
static bool photo(void *ctx,unsigned i,unsigned offset,void *out,unsigned n) {
    return portion(ctx,FIRST_PHOTO,SLOT_BYTES,i,offset,out,n);
}
Banks gp_bank_reader(GpNor *chip) {
    return (Banks){.user=chip,.read=application};
}
Internal gp_pocket_reader(GpNor *chip) {
    return (Internal){.user=chip,.slot_bytes=SLOT_BYTES,.get=photo};
}
