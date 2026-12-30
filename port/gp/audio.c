/* Candidate mono audio transport for a previously qualified, running
 * oscillator and audio front end. No power, amplifier or bias switching. */
#include "gp_audio.h"
#include "range.h"
enum {
    GUARD=32, BYTES=SOUND_SAMPLES*2, STRIDE=GUARD*2+BYTES,
    DMA_CTRL=0,SOURCE=1,TARGET=2,COUNT=3,SPRITE=4,MISC=6,
    DEVICE=0x1f4/4,EXT=0x1f8/4,STATUS=0x1fc/4,
    DONE=1,ERROR=16,RESET=0x200,BUSY=2,BUFFERED=0x8000,
    MIC=0xc0200014u,DAC=0xc00e0004u,INPUT=0x698d,OUTPUT=0x554d
};
_Static_assert(SOUND_BASE+SOUND_SLOTS*STRIDE<=0x590000,"audio allocation");
_Static_assert(SOUND_SLOTS==8 && STRIDE%32==0,"whole cache lines");
static volatile u32 *const dma=(volatile u32 *)(uintptr_t)0xd0300000;
static const volatile u32 *const timer=(volatile u32 *)(uintptr_t)0xc0020080;
static const volatile u32 *const divider=(volatile u32 *)(uintptr_t)0xd0000070;
static const volatile u32 *const microphone=(volatile u32 *)(uintptr_t)(MIC-4);
static const volatile u32 *const speaker=(volatile u32 *)(uintptr_t)(DAC-4);

static u32 address(u32 n) { return SOUND_BASE+n%SOUND_SLOTS*STRIDE; }
static bool owned(GpSound *p) {
    return p->board.owned(p->board.user,p->board.recording);
}
static bool clocks(GpSound *p) {
    if(p->board.recording) {
        /* Setup produced ...20. The running 0x9109 microphone reported
         * ...21 during a confirmed transfer. Accept these two only. */
        u32 status=*microphone;
        return (*divider&0x7ff)==0x48c && (status==0x284820 || status==0x284821);
    }
    return (timer[0]&~0x8000u)==0x2060 && timer[2]==0xf736 &&
        *speaker==0xb80f && (speaker[2]&0x180)==0x180;
}
static bool compatible(GpSound *p) {
    return *cache==p->mode && clocks(p) && (dma[EXT]&1) &&
        (dma[DEVICE]&15)==(p->board.recording?15u:10u);
}
static bool active(GpSound *p) {
    unsigned config=p->board.recording?INPUT:OUTPUT;
    return (dma[DMA_CTRL]&~(BUSY|BUFFERED))==config;
}
static bool stop(GpSound *p,bool clean) {
    bool running=p->state==SOUND_ON;
    p->state=SOUND_FAULT;
    if(running) {
        /* Do not reset a channel that may belong to another device. */
        if(!owned(p) || !active(p)) return false;
        dma[DMA_CTRL]=RESET;
        dma[STATUS]=DONE;
        if(dma[DMA_CTRL]&(BUSY|BUFFERED) || dma[STATUS]&(DONE|ERROR)) return false;
        dma[DEVICE]=(dma[DEVICE]&~15u)|p->route;
    }
    if(clean) p->state=SOUND_OFF;
    return clean;
}
static bool guard(u32 addr,bool install) {
    u32 *a=(u32 *)(uintptr_t)addr;
    u32 *b=(u32 *)(uintptr_t)(addr+GUARD+BYTES);
    for(unsigned i=0;i<GUARD/4;i++) {
        u32 stamp=addr^(0xad738b21u*(i+1));
        if(install) { a[i]=stamp; b[i]=~stamp; }
        else if(a[i]!=stamp || b[i]!=~stamp) return false;
    }
    return true;
}
bool gp_sound_prepare(GpSound *p,GpSoundBoard b) {
    if(!p || p->state!=SOUND_OFF || !b.owned || !b.milliseconds ||
       !b.owned(b.user,b.recording)) return false;
    *p=(GpSound){.board=b,.mode=*cache};
    if(!clocks(p) || (dma[DMA_CTRL]&~RESET) || !(dma[EXT]&1) ||
       dma[STATUS]&(DONE|ERROR)) return false;
    for(unsigned n=0;n<SOUND_SLOTS;n++) guard(address(n),true);
    if(!gp_lines(p->mode,true,SOUND_BASE,SOUND_SLOTS*STRIDE)) return false;
    p->supplied=b.recording?SOUND_SLOTS:0;
    p->state=SOUND_PRIMED;
    return true;
}
static void submit(GpSound *p,u32 n) {
    u32 data=address(n)+GUARD;
    dma[SOURCE]=p->board.recording?MIC:data;
    dma[TARGET]=p->board.recording?data:DAC;
    dma[COUNT]=p->board.recording?SOUND_SAMPLES/2:SOUND_SAMPLES;
}
bool gp_sound_start(GpSound *p) {
    if(!p || p->state!=SOUND_PRIMED || p->supplied<2) return false;
    if(!owned(p) || !clocks(p) || *cache!=p->mode ||
       (dma[DMA_CTRL]&~RESET) || !(dma[EXT]&1) || (dma[STATUS]&(DONE|ERROR)))
        return stop(p,false);
    p->route=dma[DEVICE]&15;
    dma[DEVICE]=(dma[DEVICE]&~15u)|(p->board.recording?15:10);
    if(!compatible(p)) return stop(p,false);
    dma[DMA_CTRL]=RESET;
    dma[MISC]=0;
    dma[SPRITE]=0;
    p->last=p->board.milliseconds(p->board.user);
    p->state=SOUND_ON;
    submit(p,0);
    dma[DMA_CTRL]=p->board.recording?INPUT:OUTPUT;
    if(!active(p)) return stop(p,false);
    submit(p,1);
    return true;
}
bool gp_sound_interrupt(GpSound *p) {
    if(!p || p->state!=SOUND_ON) return false;
    if(!owned(p)) return stop(p,false);
    u32 event=dma[STATUS];
    if(!(event&(DONE|ERROR))) return false;
    u32 t=p->board.milliseconds(p->board.user);
    /* One buffer must be active and the waiting slot must have emptied.
     * With a single pending bit two missed blocks cannot be distinguished. */
    if((event&ERROR) || !compatible(p) || !active(p) ||
       (dma[DMA_CTRL]&(BUSY|BUFFERED))!=BUSY ||
       t-p->last<12 || t-p->last>=53 ||
       (p->supplied-p->retired)<3 || (p->supplied-p->retired)>SOUND_SLOTS)
        return stop(p,false);
    dma[STATUS]=DONE;
    submit(p,p->retired+2);
    if(dma[STATUS]&(DONE|ERROR)) return stop(p,false);
    p->last=t;
    p->retired++;
    return true;
}
bool gp_sound_service(GpSound *p) {
    if(!p || p->state!=SOUND_ON) return false;
    u32 before=p->last;
    u32 t=p->board.milliseconds(p->board.user);
    if(!owned(p) || !active(p) || !compatible(p) ||
       (before==p->last && t-before>=53)) return stop(p,false);
    return p->state==SOUND_ON;
}
static bool exchange(GpSound *p,int16_t *read,const int16_t *write) {
    bool record=read!=NULL;
    if(!p || record!=p->board.recording ||
       (p->state!=SOUND_ON && (record || p->state!=SOUND_PRIMED))) return false;
    u32 index=p->supplied;
    if(index-p->retired>=SOUND_SLOTS) return false;
    u32 at=address(index);
    if(!owned(p) || !gp_lines(p->mode,false,at,STRIDE) || !guard(at,false))
        return stop(p,false);
    int16_t *slot=(int16_t *)(uintptr_t)(at+GUARD);
    for(unsigned i=0;i<SOUND_SAMPLES;i++) {
        if(record) read[i]=slot[i];
        else slot[i]=write[i];
    }
    if(!gp_lines(p->mode,true,at,STRIDE) || p->state==SOUND_FAULT)
        return stop(p,false);
    p->supplied=index+1;
    return true;
}
bool gp_sound_play(GpSound *p,const int16_t samples[SOUND_SAMPLES]) {
    return samples && exchange(p,NULL,samples);
}
bool gp_sound_record(GpSound *p,int16_t samples[SOUND_SAMPLES]) {
    return samples && exchange(p,samples,NULL);
}
bool gp_sound_end(GpSound *p) {
    if(!p || (p->state!=SOUND_ON && p->state!=SOUND_PRIMED)) return false;
    if(!stop(p,true)) return false;
    if(!gp_lines(p->mode,false,SOUND_BASE,SOUND_SLOTS*STRIDE)) return stop(p,false);
    for(unsigned i=0;i<SOUND_SLOTS;i++) if(!guard(address(i),false)) return stop(p,false);
    return true;
}
