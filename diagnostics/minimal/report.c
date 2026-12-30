#include "minimal.h"

/* Append one checkpoint. A partially written tail cannot replace an
 * earlier checkpoint. The final checksum is for torn writes, not trust. */
bool mini_note(Mini *m,Step step,unsigned status,const Choice *choice,u32 returned) {
    if(m->count>=m->limit) return false;
    u8 p[MINI_RECORD];
    bytes(p,"HMB1",4);
    p[4]=step;
    p[5]=status;
    p[6]=choice?choice->bank:NO_BANK;
    p[7]=(m->warm?1:0) | (choice && choice->trial?2:0);
    store32(p+8,m->clock);
    store32(p+12,m->watchdog);
    store32(p+16,choice?choice->release.build:0);
    store32(p+20,returned);
    store32(p+24,m->count+1);
    store32(p+28,fingerprint(p,28));
    volatile u8 *dst=m->report+m->count*MINI_RECORD;
    for(unsigned i=0;i<MINI_RECORD;i++) dst[i]=p[i];
    m->count++;
    if(!m->media || m->media->save(m,step,status,choice)) return true;
    /* The most recent persistent entry may be the previous one. Never
     * claim that a failed commit was successful in the in-memory log. */
    /* Preserve an earlier failure such as a changed clock. The function
     * still returns false for an uncommitted record in all cases. */
    if(status==FW_OK || status==PROGRESS) p[5]=FW_STORAGE;
    store32(p+28,fingerprint(p,28));
    dst[5]=p[5];
    for(unsigned i=28;i<MINI_RECORD;i++) dst[i]=p[i];
    return false;
}
