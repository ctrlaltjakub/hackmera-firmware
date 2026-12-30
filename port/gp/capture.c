#include "gp_capture.h"
#include "range.h"

/* No flash or sensor control. This component only owns the image processor's
 * receive side on a previously initialized board. See docs/CAPTURE.md. */
static volatile u32 *const isp=(volatile u32 *)(uintptr_t)0xd0800000;

static u32 *const area=(u32 *)(uintptr_t)GP_RAW_LO;
enum {
    RANGE=(GP_RAW_HI-GP_RAW_LO)/4, VISIBLE=SENSOR_BYTES/4, GUARD=GP_GUARD/4,
    EXTENT=GP_RAW_EXTENT/4, END=16, OVERFLOW=8, PARK=0xf8500000u,
    CLOCK_BOUND=160, POLL_BOUND=350000,
    WINDOW=0xd8/4, LEFT=0xdc/4, WIDTH=0xe0/4, HEIGHT=0xe8/4,
    EFFECTS=0xd0/4, ENABLE=0x158/4, STATUS=0x164/4, PROCESS=0x180/4,
    TABLE=0x194/4, CLAMP=0x208/4, FIFO=0x230/4, PIXEL_FORMAT=0x240/4,
    A=0x300/4, A_SIZE=0x304/4, B=0x308/4, B_SIZE=0x30c/4,
    RAW=0x310/4, GEOMETRY=0x314/4, OFFSET=0x318/4, ROUTE=0x324/4,
    PREVIEW=(600<<12)|800, ROWS=RAW_HEIGHT+GP_PAD_ROWS, STRIDE_WORDS=GP_RAW_STRIDE/2,
    SHAPE=(ROWS<<12)|STRIDE_WORDS
};
_Static_assert(SENSOR_BYTES==RAW_HEIGHT*GP_RAW_STRIDE && GP_RAW_HI<=0x780000,"raw allocation");
_Static_assert(!(GP_RAW_LO%32 || GP_RAW_HI%32 || SENSOR_BYTES%32),"whole cache lines");

static bool parked(void) {
    /* The original application enters Photo with the full sensor still
     * selected. Wait for the observed 4:3 crop before borrowing this path.
     * The preview dimensions alone cannot establish that the crop is live. */
    return isp[WINDOW]==1 && isp[LEFT]==(RAW_WIDTH-960)/2 &&
        isp[WIDTH]==960 && isp[HEIGHT]==RAW_HEIGHT &&
        isp[A]==PARK && isp[B]==PARK && !isp[ROUTE] && isp[A_SIZE]==PREVIEW &&
        isp[B_SIZE]==PREVIEW && !isp[OFFSET] && isp[0x018/4]==0x8040 &&
        isp[0x228/4]==0xa0 && isp[0x600/4]==16 && (isp[ENABLE]&END);
}
static bool ready(void) {
    return parked() && isp[RAW]==PARK && isp[PIXEL_FORMAT]==0xc320 && !isp[GEOMETRY] &&
        isp[CLAMP]==0x1320 && isp[FIFO]==0x8a0 && isp[PROCESS]==0x3001e0 &&
        isp[TABLE]==0x8f && isp[EFFECTS]==0x1d3;
}
static bool lines(u32 mode,bool prepare) {
    return gp_lines(mode,prepare,GP_RAW_LO,RANGE*4);
}
static u32 marker(u32 i) { return 0x98bafcedu^(i*0x3c6ef35fu); }
static void cover(void) {
    for(u32 i=0;i<RANGE;i++) area[i]=marker(i);
}
static CaptureResult inspect(void) {
    for(u32 i=0;i<GUARD;i++) {
        unsigned end=GUARD+EXTENT+i;
        if(area[i]!=marker(i) || area[end]!=marker(end)) return GP_OVERRUN;
    }
    /* Reject even one untouched 16-byte group within the visible array.
     * The additional eight lines are scratch, never part of a photograph. */
    for(u32 i=GUARD;i<GUARD+VISIBLE;i+=4)
        if(area[i]==marker(i) && area[i+1]==marker(i+1) &&
           area[i+2]==marker(i+2) && area[i+3]==marker(i+3)) return GP_INCOMPLETE;
    return GP_CAPTURE_OK;
}
static u32 digest(void) {
    u32 h=2166136261u;
    for(unsigned i=GUARD;i<GUARD+EXTENT;i++) h=(h^area[i])*16777619u;
    return h;
}
static CaptureResult boundary(GpCapture *p) {
    u32 start=p->milliseconds(p->user);
    for(unsigned n=0;n<POLL_BOUND;n++) {
        u32 flags=isp[STATUS];
        if(flags&OVERFLOW) return GP_OVERFLOW;
        if(p->milliseconds(p->user)-start>=CLOCK_BOUND) break;
        if(flags&END) {
            if(!p->owned(p->user)) return GP_CHANGED;
            isp[STATUS]=END;
            return GP_CAPTURE_OK;
        }
    }
    return GP_NO_FRAME;
}
static bool receiving(unsigned format) {
    return parked() && isp[RAW]==GP_RAW_START && isp[GEOMETRY]==SHAPE &&
           isp[PIXEL_FORMAT]==format && isp[CLAMP]==0x1500 && isp[FIFO]==0x8f0;
}
static void prepare(void) {
    isp[GEOMETRY]=SHAPE;
    isp[FIFO]=0x8f0;
    isp[CLAMP]=0x1000|RAW_WIDTH;
    isp[PROCESS]&=~0x60u;
    isp[RAW]=GP_RAW_START;
}
static void collect(void) {
    isp[TABLE]=0;
    isp[EFFECTS]&=~0x180u;
    isp[PIXEL_FORMAT]=0xc300;
    isp[PIXEL_FORMAT]=0xc301;
}
static void withdraw(void) {
    /* Park the destination before touching the colour path again. */
    isp[RAW]=PARK;
    isp[PIXEL_FORMAT]=0xc300;
    isp[PIXEL_FORMAT]=0xc320;
    isp[GEOMETRY]=0;
    isp[TABLE]=0x8f;
    isp[EFFECTS]=0x1d3;
    isp[PROCESS]=0x3001e0;
    isp[FIFO]=0x8a0;
    isp[CLAMP]=0x1320;
}

CaptureResult gp_receive(GpCapture *p,const u8 **packed) {
    if(packed) *packed=NULL;
    if(!p || !packed || !p->milliseconds || !p->owned || p->stopped ||
       p->sensor!=SUPERPIX_140A || !p->owned(p->user)) return GP_UNQUALIFIED;
    if(!ready()) return GP_UNPARKED;
    p->stopped=true;
    u32 mode=*cache;
    cover();
    if(!lines(mode,true)) return GP_CACHE_ERROR;
    if(!p->owned(p->user)) return GP_CHANGED;
    if(isp[STATUS]&OVERFLOW) return GP_OVERFLOW;
    isp[STATUS]=END;
    CaptureResult rc=boundary(p);
    if(rc) return rc;
    if(!ready()) return GP_CHANGED;
    prepare();
    rc=boundary(p);
    if(!rc && (!receiving(0xc320) || isp[PROCESS]!=0x300180)) rc=GP_CHANGED;
    if(!rc) {
        collect();
        rc=boundary(p);
        if(!rc && (!receiving(0xc301) || isp[TABLE] || isp[EFFECTS]!=0x53)) rc=GP_CHANGED;
    }
    if(!p->owned(p->user)) return GP_CHANGED;
    if(isp[RAW]!=GP_RAW_START && isp[RAW]!=PARK) return GP_CHANGED;
    withdraw();
    if(rc) return rc;
    u32 first=0;
    for(unsigned pass=0;pass<2;pass++) {
        rc=boundary(p);
        if(rc) return rc;
        if(!ready()) return GP_CHANGED;
        if(!lines(mode,false)) return GP_CACHE_ERROR;
        rc=inspect();
        if(rc) return rc;
        u32 value=digest();
        if(pass && value!=first) return GP_LATE;
        first=value;
    }
    if(!p->owned(p->user) || !ready() || (isp[STATUS]&OVERFLOW)) return GP_CHANGED;
    if(!++p->serial) p->serial=1;
    p->stopped=false;
    *packed=(const u8 *)(uintptr_t)GP_RAW_START;
    return GP_CAPTURE_OK;
}
