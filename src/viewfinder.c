#include "meter.h"

/* A preview samples complete BGGR squares in the same 960 x 720 window as
 * the still. Each vector contains an even source x and starts on blue. */
typedef struct {unsigned red,green,blue;} Colour;
static inline Colour square(const u8 *p,unsigned shift) {
    unsigned a=p[0]|(p[1]<<8)|(p[2]<<16);
    p+=1600;
    unsigned b=p[0]|(p[1]<<8)|(p[2]<<16);
    a>>=shift;
    b>>=shift;
    return (Colour){(b>>10)&1023,(((a>>10)&1023)+(b&1023)+1)>>1,a&1023};
}
static inline Colour colour(const u8 *y,int x) {
    return square(y+((x*5)>>1),(x&1)*4);
}
static inline unsigned y_of(Colour p) {
    return (77*p.red+150*p.green+29*p.blue+128)>>8;
}
static inline Colour display(const Scratch *s,Colour c) {
    return (Colour){s->lut[0][c.red],s->lut[1][c.green],s->lut[2][c.blue]};
}
static inline Colour four(Colour a,Colour b,Colour c,Colour d) {
    return (Colour){(a.red+b.red+c.red+d.red+2)>>2,
                    (a.green+b.green+c.green+d.green+2)>>2,
                    (a.blue+b.blue+c.blue+d.blue+2)>>2};
}
static int byte(int n) {return n<0?0:n>255?255:n;}
static inline void chroma(u8 *out,Colour c) {
    int r=c.red,g=c.green,b=c.blue;
    out[0]=byte(128+((-43*r-85*g+128*b+128)>>8));
    out[1]=byte(128+((128*r-107*g-21*b+128)>>8));
}

/* Normal sampling resolves four luma values with shared chroma. Fine
 * sampling averages four raw squares per luma value before gamma. */
static inline Colour sample(const u8 *row,int x,bool fine) {
    if(!fine) return colour(row,x);
    return four(colour(row,x),colour(row,x+1),colour(row+3200,x),colour(row+3200,x+1));
}
/* Each viewfinder tile is ultimately reduced to one RGB565 pixel. Invert
 * the LCD mapping before choosing sensor sites. The spare columns/rows feed
 * neighbours in the effects engine without shifting the visible image. */
typedef struct {u16 a,b;} Sites;
static Sites locations(unsigned k,unsigned tiles,unsigned dots,unsigned width,Sampling rate) {
    unsigned target=((2*k+1)*dots)/(2*tiles);
    unsigned shift=rate==FINE_VIEW?2*dots:0;
    unsigned first=rate==QUICK_VIEW?2:1;
    return (Sites){((4*target+first)*width-shift)/(4*dots),
                   ((4*target+3)*width-shift)/(4*dots)};
}
static void render(const u8 *raw,u8 *gp,const Scratch *s,Sampling sampling) {
    enum { W=PREVIEW_W, H=PREVIEW_H };
    Sites xpair[W/2];
    for(int x=0;x<W/2;x++) xpair[x]=locations(x,W/2,VIEW_W,480,sampling);
    for(int y=0;y<H/2;y++,gp+=3*W) {
        Sites rows=locations(y,H/2,LCD_H,360,sampling);
        const u8 *row0=raw+3200*rows.a+200;
        const u8 *row1=raw+3200*rows.b+200;
        for(int x=0;x<W/2;x++) {
            u8 *top=gp+2*x;
            int first=xpair[x].a,last=xpair[x].b;
            if(sampling==QUICK_VIEW) {
                Colour c=display(s,colour(row0,first));
                top[0]=top[1]=top[2*W]=top[2*W+1]=y_of(c);
                chroma(top+W,c);
                continue;
            }
            Colour a=display(s,sample(row0,first,sampling==FINE_VIEW));
            Colour b=display(s,sample(row0,last,sampling==FINE_VIEW));
            Colour c=display(s,sample(row1,first,sampling==FINE_VIEW));
            Colour d=display(s,sample(row1,last,sampling==FINE_VIEW));
            top[0]=y_of(a);top[1]=y_of(b);
            top[2*W]=y_of(c);top[2*W+1]=y_of(d);
            chroma(top+W,four(a,b,c,d));
        }
    }
}
bool raw_preview(const u8 *frame,unsigned size,u8 *gp,Scratch *scratch,Sampling sampling) {
    if(!frame || size!=SENSOR_BYTES || !gp || !scratch || (unsigned)sampling>FINE_VIEW) return false;
    hm_balance(frame,scratch);
    render(frame,gp,scratch,sampling);
    return true;
}
