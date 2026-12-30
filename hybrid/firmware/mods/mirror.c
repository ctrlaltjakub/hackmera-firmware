#ifdef HM_MIRROR_LAB
#include "mods.h"

/* Supervised v008 trial. The ordinary driver can buffer primary FAT
 * writes. Do not copy its changes until the actual cache page reaches SD. */
#define VOLUME 0x1a89fcu
#define CACHE  0x151620u
#define BLOCKS 0x151700u
#define READ  ((int(*)(int,u32,u32 *,u32))0x26d10)
#define WRITE ((int(*)(int,u32,const u32 *,u32))0x26f70)
enum { PAGE=64, WORDS=128, BYTES=(PAGE+2)*WORDS*4 };
static u32 *old;
volatile u32 mirrors[16];
enum { STATE=3, FLUSHES, GOOD, CHANGES, VERIFIED, SKIPPED, READ_FAIL,
       PRIMARY_FAIL, PRIMARY_MISS, CONFLICT, SECONDARY_FAIL, SECONDARY_MISS };
enum { OFF, ENABLED, CHECKING, SUSPENDED };

/* Use only the original on-card FAT32 metadata cache. Both drive and
 * controller must agree on two active copies and the bounds of both.
 * The first cache page can include reserved sectors. The final page
 * can contain a stale prefix of FAT2. Never submit these cache bytes. */
static u32 area(u32 sector,const u32 *data,u32 first){
    u32 index=((u32)data-BLOCKS)>>15;
    if(index>=10 || (u32)data!=BLOCKS+(index<<15) ||
       RAM32(VOLUME+12)!=2 || RAM32(VOLUME+72) ||
       (RAM32(VOLUME+36)&128) || *(volatile u8 *)(CACHE+4)!=32 ||
       *(volatile u8 *)(CACHE+3)!=1)return 0;
    u32 span=RAM32(CACHE+20), end=first+span;
    if(!first || !span || span>0x200000 || RAM32(VOLUME+52)>span*128 ||
       end<=first || end+span<=end ||
       first!=RAM32(CACHE+32) || first!=RAM32(VOLUME+16) ||
       span!=RAM32(VOLUME+56) ||
       end!=RAM32(CACHE+36) || end+span!=RAM32(VOLUME+48) ||
       (sector&63) || sector>=end || sector+PAGE<=first)return 0;
    return span;
}

/* Bounds are a property of the volume. A cache entry can already be
 * retiring at flush time. Never use an invalid entry to update FAT2,
 * but still exclude the neighboring sectors from the primary write. */
static int current(u32 sector,const u32 *data){
    u32 slot=CACHE+40+(((u32)data-BLOCKS)>>15)*16;
    return RAM32(slot)==sector && RAM32(slot+4)==(u32)data &&
           *(volatile u8 *)(slot+13)==1;
}

static int online(void){
    /* As in hm_mounted the UI's CARD_OUT bit is still stale inside
     * the first mount callback. Use driver error and volume instead. */
    return !RAM32(0x11fb28) && !RAM32(0x151610) && hm_mounted();
}

static int equal(const u32 *a,const u32 *b){
    for(int i=0;i<WORDS;i++)if(a[i]!=b[i])return 0;
    return 1;
}

static int verify(u32 sector,const u32 *expected,u32 *observed,int mismatch){
    /* No stale byte may masquerade as a successful partial read. */
    for(int i=0;i<WORDS;i++)observed[i]=~expected[i];
    if(READ(0,sector,observed,1))return READ_FAIL;
    return equal(expected,observed)?0:mismatch;
}

static int mirror_page(u32 sector,const u32 *data,u32 span,u32 first){
    /* Submit the actual primary readback, never a live mutable cache
     * pointer. Keep separate storage for the old and new secondary reads. */
    u32 *primary=old+PAGE*WORDS,*check=primary+WORDS;
    for(u32 i=0;i<PAGE;i++){
        if(sector+i<first || sector+i>=first+span)continue;
        const u32 *before=old+i*WORDS,*after=data+i*WORDS;
        if(equal(before,after))continue;
        mirrors[CHANGES]++;
        int error=verify(sector+i,after,primary,PRIMARY_MISS);
        if(!error)error=verify(sector+span+i,before,check,CONFLICT);
        if(error)return error;
        if(mirrors[STATE]!=CHECKING || !online() ||
           area(sector,data,first)!=span || !current(sector,data) ||
           !equal(primary,after))return SKIPPED;
        if(WRITE(0,sector+span+i,primary,1))return SECONDARY_FAIL;
        error=verify(sector+span+i,primary,check,SECONDARY_MISS);
        if(error)return error;
        mirrors[VERIFIED]++;
    }
    return 0;
}

/* Keep the original write and result for every FAT1 sector in this
 * page, even on failure. Clip verified edges even if mirroring already
 * stopped, so a later stale flush cannot modify adjacent sectors. */
static int mirror_gate(int drive,u32 sector,const u32 *data,u32 n){
    mirrors[FLUSHES]++;
    /* Clip using exactly the pair of bounds just validated, never a
     * second volatile fetch that could change the unsigned lengths. */
    u32 first=RAM32(CACHE+32),begin=0;
    u32 span=(!drive && n==PAGE)?area(sector,data,first):0;
    if(span){
        if(sector<first)begin=first-sector;
        if(first+span-sector<PAGE)n=first+span-sector;
        n-=begin;
    }
    const u32 *src=data+begin*WORDS;
    /* Once the USB storage service owns the card, local file operations
     * must never replace a sector the host could have changed. The host
     * uses its own path, outside this guest filesystem cache. */
    if(span && RAM32(0x11fb28)){
        mirrors[SKIPPED]++;
        mirrors[STATE]=SUSPENDED;
        return 1;
    }
    if(!span || mirrors[STATE]!=ENABLED || !online() || !current(sector,data)){
        mirrors[SKIPPED]++;
        mirrors[STATE]=SUSPENDED;
        return WRITE(drive,sector+begin,src,n);
    }
    mirrors[STATE]=CHECKING;
    /* A driver that returns early can leave last time's valid-looking
     * page behind. Require the final byte to have been transferred.
     * An unusual real value equal to the marker suspends mirroring. */
    volatile u8 *end=(volatile u8 *)(old+(begin+n)*WORDS)-1;
    *end=0xa5;
    int pre=READ(drive,sector+begin,old+begin*WORDS,n) || *end==0xa5;
    int rc=WRITE(drive,sector+begin,src,n);
    int error=rc?PRIMARY_FAIL:pre?READ_FAIL:mirror_page(sector,data,span,first);
    if(error || mirrors[STATE]!=CHECKING){
        if(error)mirrors[error]++;
        mirrors[STATE]=SUSPENDED;
    }else{
        mirrors[GOOD]++;
        mirrors[STATE]=ENABLED;
    }
    return rc;
}

void mirror_install(void){
    /* All five v008 paths flushing a 64-sector cache page, including
     * eviction. Keep the first call conditional. Never hook host I/O. */
    static const u32 sites[]={0xe0454,0xe063c,0xe07cc,0xe09d0,0xe0ac8};
    if(hash32((void *)0xe040c,0x9ac)!=0xa5dbf0c9 ||
       hash32((void *)0x26d10,0x2e4)!=0x4d37ff4f)return;
    for(int i=0;i<5;i++){
        u32 pc=sites[i];
        if(RAM32(pc)!=(branch(pc,0x26f70)^(i?0:0xf0000000u)))return;
    }
    u32 p=(u32)fw_malloc(BYTES+32);
    if(p>=0x1a0000 && p<=0x800000-BYTES-32){
        old=(u32 *)((p+31)&~31u);
        mirrors[STATE]=ENABLED;
    }else mirrors[STATE]=SUSPENDED;
    for(int i=0;i<5;i++){
        u32 pc=sites[i];
        RAM32(pc)=branch(pc,(u32)mirror_gate)^(i?0:0xf0000000u);
    }
}
#endif
