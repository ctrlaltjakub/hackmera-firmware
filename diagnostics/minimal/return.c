/* Returning startup trial. Both banks stay in private RAM. The optional
 * recovery build accepts only a signed copy of the exact fixed second test
 * body, read from a single sector. No address or action comes from media. */
#include "minimal.h"
#ifdef MINI_RESCUE_TEST
extern bool rescue_load(u8 *sector,u8 *summary);
#endif
typedef struct {
    MiniStore bank;
    u8 work[FW_HEADER+MINI_CODE];
    u8 output[MINI_CODE];
    u8 progress[14*MINI_RECORD];
    u8 summary[12];
    u8 guard[128];
} Lab;
_Static_assert(offsetof(Lab,output)==14592,"Entry address");
_Static_assert(offsetof(Lab,progress)==18688,"Report address");
_Static_assert(sizeof(Lab)<=20480,"Stack overlap");
extern Lab card_memory __attribute__((visibility("hidden")));
extern const Examples fixture __attribute__((visibility("hidden")));
const Examples fixture __attribute__((section(".example")))={.key={255}};

static bool guard(const Lab *l) {
    for(unsigned i=0;i<sizeof l->guard;i++) if(l->guard[i]!=0x5a) return false;
    return true;
}

static bool returned(const Mini *m,unsigned n,u32 expected) {
    if(m->count!=n) return false;
    const u8 *r=(const u8*)m->report+(n-1)*MINI_RECORD;
    return same(r,"HMB1",4) && r[4]==RETURNED && r[5]==FW_OK &&
           r[6]==expected-1 && r[7]==(expected==2?2:0) &&
           read32(r+16)==expected && read32(r+20)==expected &&
           read32(r+24)==n && read32(r+28)==fingerprint(r,28);
}

#ifdef MINI_REENTER
/* A second, distinct lab program. The caller requests another round
 * only after a complete stage or trial. No state lives on an old stack. */
__attribute__((visibility("hidden")))
u32 return_boot(u32 clock,u32 mode,u32 round) {
    Lab *l=&card_memory;
    if(round>=3 || clock!=0x8c1d || mode!=0x8005) return 0;
    unsigned previous=round==0?0:round==1?6:10;
    Mini m={&l->bank,&fixture,l->work,l->output,l->progress,clock,mode,previous,14,false,NULL};
    if(!round) {
        clear(l,sizeof *l);
        for(unsigned i=0;i<sizeof l->guard;i++) l->guard[i]=0x5a;
        if(!mini_init(&m)) return 0;
    } else {
        if(!guard(l)) return 0;
        clear(l->work,sizeof l->work);
        clear(l->output,sizeof l->output);
    }
    if(mini_run(&m,!round)!=FW_OK || !guard(l)) return 0;
    if(!round) return m.count==6 && l->progress[5*MINI_RECORD+4]==STAGED;
    if(!returned(&m,previous+4,round==1?2:1)) return 0;
    if(round==1) return 1;
    Update status=FW_OK;
    unsigned ran=3;
#else
__attribute__((visibility("hidden")))
u32 return_boot(u32 clock,u32 mode) {
    Lab *l=&card_memory;
    clear(l,sizeof *l);
    for(unsigned i=0;i<sizeof l->guard;i++) l->guard[i]=0x5a;
    Mini m={&l->bank,&fixture,l->work,l->output,l->progress,clock,mode,0,14,false,NULL};
#ifdef MINI_RESCUE_TEST
    if(clock!=0x8c1d || mode!=0x8005 || !rescue_load(l->work,l->summary)) return 0;
    u32 challenge=read32(l->work+508);
    Examples supplied;
    bytes(&supplied,&fixture,offsetof(Examples,second));
    bytes(supplied.second,l->work,FW_HEADER);
    m.examples=&supplied;
    clear(l->work,sizeof l->work);
    clear(l->summary,sizeof l->summary);
#endif
    Update status=FW_UNKNOWN;
    unsigned ran=0;
    if(gp_entry_expected(clock,mode) && mini_init(&m)) {
        status=mini_run(&m,true);
        if(status==FW_OK) {
            if(!guard(l) || m.count!=6 || l->progress[5*MINI_RECORD+4]!=STAGED)
                return 0;
            ran=1;
            clear(l->work,sizeof l->work);
            clear(l->output,sizeof l->output);
            status=mini_run(&m,false);
        }
        if(status==FW_OK) {
            if(!guard(l) || !returned(&m,10,2)) return 0;
            ran=2;
            clear(l->work,sizeof l->work);
            clear(l->output,sizeof l->output);
            status=mini_run(&m,false);
        }
        if(status==FW_OK) {
            if(!guard(l) || !returned(&m,14,1)) return 0;
            ran=3;
        }
    }
    if(!guard(l)) return 0;
#endif
    /* Compact proof for a caller with room for three words. The host
     * reproduces the full record sequence and checks its fingerprint. */
    u8 *p=l->summary;
    p[0]=0x48; p[1]=ran; p[2]=m.count; p[3]=status;
    store32(p+4,fingerprint(l->progress,m.count*MINI_RECORD));
#ifdef MINI_RESCUE_TEST
    p[0]='R';
    store32(p+8,fingerprint(p,8)^challenge);
#else
    store32(p+8,fingerprint(p,8));
#endif
    return read32(p);
}
