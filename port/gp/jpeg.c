/* Dedicated baseline encoder on the simulated GP video port.
 * No table, input pointer, stride or bitstream address comes from USB. */
#include "gp_jpeg.h"
#include "range.h"
static volatile u32 *const codec=(volatile u32 *)(uintptr_t)0xd0700000;
enum {
    JFIF=0x1210/4, RESTART=0x1220/4, PROGRESSIVE=0x1238/4,
    WIDTH=0x12c4/4, HEIGHT=0x12cc/4, PAD_W=0x12d8/4, PAD_H=0x12e0/4,
    Y=0x2380/4, CB, CR, READ_MODE, CONTROL=0x23c0/4, CAPACITY, SCAN=0x23cc/4,
    PACKING, RING, IMAGE_BYTES, RESET, EVENTS, FLAGS, COUNT=0x23f4/4,
    DONE=1, RUN=0x50a1, PARK=0xf8500000u, HEADER=601,
    POLLS=180000, TIMEOUT=125
};
static const u8 tables[]={
#include "huffman.inc"
};
_Static_assert(sizeof tables==432 && HEADER<1024,"packet prefix");
_Static_assert(offsetof(VideoFrame,scan)%32==0 && sizeof(VideoFrame)%32==0,"cache lines");

/* Use the independent image developer's smooth quantization curve.
 * The controller reads in raster order and JPEG stores in zigzag order. */
static u8 quant(unsigned i,unsigned chroma,bool photo) {
    unsigned x=i%8,y=i/8;
    if(photo) return 5+(x*x+y*y+2)/3;
    return (chroma?12:8)+(x*x+y*y+1)/2;
}
static void header(u8 *q,unsigned w,unsigned h,bool photo) {
    static const u8 zig[64]={
        0,1,8,16,9,2,3,10,17,24,32,25,18,11,4,5,12,19,26,33,40,48,41,34,27,20,13,6,
        7,14,21,28,35,42,49,56,57,50,43,36,29,22,15,23,30,37,44,51,58,59,52,45,38,31,
        39,46,53,60,61,54,47,55,62,63
    };
    u8 lead[]={255,216,255,219,0,132};
    bytes(q,lead,sizeof lead);
    q+=sizeof lead;
    for(unsigned t=0;t<2;t++) {
        *q++=t;
        for(unsigned j=0;j<64;j++) *q++=quant(zig[j],t,photo);
    }
    u8 sof[]={255,192,0,17,8,h>>8,h,w>>8,w,3,1,0x22,0,2,0x11,1,3,0x11,1};
    u8 sos[]={255,218,0,12,3,1,0,2,17,3,17,0,63,0};
    _Static_assert(HEADER==sizeof lead+130+sizeof sof+sizeof tables+sizeof sos,"header length");
    bytes(q,sof,sizeof sof);
    q+=sizeof sof;
    bytes(q,tables,sizeof tables);
    bytes(q+sizeof tables,sos,sizeof sos);
}
static bool reset(void) {
    codec[EVENTS]=0;
    codec[RESET]=16;
    unsigned n=4096;
    while((codec[RESET]&16) && --n) {}
    if(!n) return false;
    codec[CONTROL]=0;
    codec[RESET]=3;
    codec[RESET]=0;
    codec[FLAGS]=0x17f;
    codec[Y]=codec[CB]=codec[CR]=codec[SCAN]=PARK;
    return !codec[CONTROL] && !codec[FLAGS] && !codec[EVENTS] &&
        codec[Y]==PARK && codec[SCAN]==PARK;
}
static bool program(VideoFrame *f,unsigned w,unsigned h,u32 plane,bool photo) {
    unsigned padded_rows=(h+15)&~15u;
    codec[PROGRESSIVE]=0;
    codec[JFIF]=1;
    codec[RESTART]=0;
    codec[RING]=0;
    codec[READ_MODE]=0;
    codec[PACKING]=0;
    codec[CONTROL]=0xa0;
    codec[WIDTH]=w;
    codec[HEIGHT]=h;
    /* A 1080-row job reported 1080 extended rows during encoding
     * while fetching 1088 rows. Only the two exact geometries fit the
     * prepared plane. Never derive a transfer length from readback. */
    unsigned extended=codec[PAD_H];
    if(codec[PAD_W]!=w || (extended!=h && extended!=padded_rows) ||
       plane!=w*padded_rows*3/2) return false;
    for(unsigned j=0;j<128;j++) codec[j]=quant(j%64,j/64,photo);
    codec[IMAGE_BYTES]=plane;
    codec[CB]=codec[CR]=0;
    codec[Y]=(uintptr_t)f->plane;
    codec[CAPACITY]=VIDEO_SCAN;
    codec[SCAN]=(uintptr_t)f->scan;
    return codec[WIDTH]==w && codec[HEIGHT]==h && codec[IMAGE_BYTES]==plane &&
        codec[CAPACITY]==VIDEO_SCAN && codec[Y]==(uintptr_t)f->plane &&
        codec[SCAN]==(uintptr_t)f->scan && !codec[FLAGS] && codec[CONTROL]==0xa0;
}
static u8 mark(unsigned pos) {
    return (pos*157u)^(pos>>6)^0xb9;
}
static bool guards(const VideoFrame *f) {
    for(unsigned i=0;i<VIDEO_GUARD;i++)
        if(f->prefix[i]!=mark(i) || f->suffix[i]!=mark(i+1)) return false;
    return true;
}
static bool valid_scan(const u8 *scan,u32 n) {
    if(n<4 || n>VIDEO_SCAN || scan[n-2]!=255 || scan[n-1]!=217) return false;
    for(u32 i=0;i<n-2;i++)
        if(scan[i]==255 && (++i>=n-2 || scan[i])) return false;
    return true;
}
bool gp_encode(GpJpeg *p,VideoFrame *f,FrameMode mode,Packet *out) {
    if(!out) return false;
    *out=(Packet){0};
    if(!p || p->stopped || !p->milliseconds || !p->owns || !f ||
       (uintptr_t)f%32 || (uintptr_t)f<0x40000 || (uintptr_t)f>0x500000-sizeof *f ||
       !p->owns(p->user,f) || (unsigned)mode>PHOTO_1080 ||
       codec[CONTROL]&3 || codec[EVENTS]) return false;
    unsigned w=mode==CAMERA_240?320:mode==CAMERA_720?1280:1440;
    unsigned h=mode==CAMERA_240?240:mode==CAMERA_720?720:1080;
    u32 active=w*h*3/2,plane=w*((h+15)&~15u)*3/2;
    if(plane>sizeof f->plane) return false;
    p->stopped=true;
    u32 cache_mode=*cache;
    if(!reset()) return false;
    for(unsigned i=active;i<plane;i++) f->plane[i]=f->plane[i-3*w];
    for(unsigned i=0;i<VIDEO_GUARD;i++) {
        f->prefix[i]=mark(i);
        f->suffix[i]=mark(i+1);
    }
    /* FF followed by FF cannot occur inside a stuffed entropy scan.
     * Eliminate a previous valid end marker and any reusable old blocks. */
    for(unsigned i=0;i<VIDEO_SCAN/4;i++) f->erase[i]=0xffffffffu;
    if(!gp_lines(cache_mode,true,(uintptr_t)f->plane,plane) ||
       !gp_lines(cache_mode,true,(uintptr_t)f->prefix,sizeof *f-VIDEO_PLANE) ||
       !program(f,w,h,plane,mode==PHOTO_1080) || !p->owns(p->user,f)) return false;
    u32 begin=p->milliseconds(p->user);
    codec[CONTROL]=RUN;
    for(unsigned i=0;i<POLLS;i++) {
        if(p->milliseconds(p->user)-begin>TIMEOUT || !p->owns(p->user,f)) break;
        unsigned flags=codec[FLAGS];
        if(flags==0) continue;
        if(flags!=DONE) break;
        u32 n=codec[COUNT];
        if(n<4 || n>VIDEO_SCAN || codec[COUNT]!=n || codec[FLAGS]!=DONE) break;
        if(!reset() || !gp_lines(cache_mode,false,(uintptr_t)f->prefix,sizeof *f-VIDEO_PLANE) ||
           !guards(f) || !valid_scan(f->scan,n)) return false;
        u8 *file=(u8 *)f+offsetof(VideoFrame,scan)-HEADER;
        header(file,w,h,mode==PHOTO_1080);
        *out=(Packet){file,HEADER+n};
        p->stopped=false;
        return true;
    }
    /* No further writes or reuse if another owner took over. */
    if(p->owns(p->user,f)) reset();
    return false;
}
