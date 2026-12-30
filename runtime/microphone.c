#include "microphone.h"

enum { STEPS=376, STRIDE=375, TAPS=2*MIC_RADIUS };
static const int16_t table[STEPS/2+1][TAPS]={
#include "resample.inc"
};

static int16_t sample(const int16_t *begin,unsigned phase) {
    if(!phase) return begin[MIC_RADIUS-1];
    bool reverse=phase>STEPS/2;
    const int16_t *coef=table[reverse?STEPS-phase:phase];
    int sum=0;
    if(reverse) {
        for(int i=0;i<TAPS;i++) sum+=begin[TAPS-1-i]*coef[i];
    } else {
        for(int i=0;i<TAPS;i++) sum+=begin[i]*coef[i];
    }
    /* The generator verifies the worst possible signed sum. Ringing
     * near a full-scale transition must saturate instead of wrapping. */
    int result=sum<0?-((-sum+8192)>>14):(sum+8192)>>14;
    return (int16_t)limit(result,-32768,32767);
}

unsigned microphone_feed(Microphone *p,const int16_t *src,unsigned n,int16_t *dest) {
    if(!p || !src || !dest || !n || n>MIC_BLOCK) return 0;
    if(!p->started) {
        for(int i=0;i<2*TAPS;i++) p->history[i]=src[0];
        p->pending=MIC_RADIUS;
        p->started=true;
    }
    unsigned count=0;
    for(unsigned i=0;i<n;i++) {
        unsigned pos=p->position;
        p->history[pos]=p->history[pos+TAPS]=src[i];
        p->position=pos+1==TAPS?0:pos+1;
        if(p->pending) { p->pending--;continue; }
        /* Keep exact integer phase across arbitrary block boundaries. */
        while(p->phase<STEPS) {
            dest[count++]=sample(p->history+p->position,p->phase);
            p->phase+=STRIDE;
        }
        p->phase-=STEPS;
    }
    return count;
}
unsigned microphone_finish(Microphone *p,int16_t *dest) {
    if(!p || !dest || !p->started) return 0;
    int16_t tail[MIC_RADIUS];
    for(int i=0;i<MIC_RADIUS;i++) tail[i]=p->history[p->position+TAPS-1];
    unsigned n=microphone_feed(p,tail,MIC_RADIUS,dest);
    *p=(Microphone){0};
    return n;
}
