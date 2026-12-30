/* Identical fixed-point pipeline in the browser, ARM module and native tests.
   GP420 stores each pair of rows as Y0, interleaved CbCr, Y1. */
#include "film.h"
static inline int clamp(int x) { return x < 0 ? 0 : (x>255 ? 255 : x); }

/* A spatially correlated, non-tiling luminance field. Two single-pole
 * filters give overlapping clumps. Fine noise remains at every scale.
 * The running state is one signed 16-bit value per column, reused every
 * row. Gain compensates for the variance lost to the low-pass filters.
 * With a fixed input, the camera and web preview start at the same seed. */
static void emulsion(u8 *base,int w,int h,int strength,int size,u32 random){
    static int16_t columns[960];
    static const int alpha[]={226,158,105,66};
    static const int boost[]={250,439,722,1230};
    static const int fine[]={34,48,57,65};
    int a=alpha[size-1],gain=boost[size-1],micro=fine[size-1];
    u8 amplitude[256];
    for(int i=0;i<256;i++){
        /* Keep black and paper white clean, strongest in the midtones. */
        amplitude[i]=(strength*(64+((i*(255-i)*220)>>14))+128)>>8;
    }
    for(int x=0;x<w;x++)columns[x]=0;
    for(int y=0;y<h;y++){
        u8 *p=base+(y/2)*3*w+(y&1)*2*w;
        int line=0;
        for(int x=0;x<w;x++){
            random=random*1664525u+1013904223u;
            int n=(int)(random>>24)+(int)((random>>16)&255)-255;
            line+=((n*32-line)*a+128)>>8;
            int smooth=columns[x];
            smooth+=((line-smooth)*a+128)>>8;
            columns[x]=smooth;
            int density=(smooth*gain+n*(micro*32)+4096)>>13;
            int v=p[x];
            p[x]=clamp(v+((density*amplitude[v]+128)>>8));
        }
    }
}
#if defined(HM_PREVIEW) || defined(__wasm__)
/* The first DNG format predates the new grain process. Keep that
 * development available to the gallery without costing camera memory. */
static inline int noise(unsigned x,unsigned y) {
    u32 z=0x5da7d053u ^ (x*0x4fe53a07u) ^ (y*0x9e3779b9u);
    z^=z>>16;
    z*=0x7feb352du;
    z^=z>>15;
    return (int)(z&255)+(int)((z>>8)&255)-255;
}
static inline int modulate(int v,int n,int strength) {
    return clamp(v+((n*strength+128)>>8));
}
#endif
static int valid(int w,int h) {return w>=2 && h>=2 && w<=1920 && h<=1440 && !((w|h)&1);}

/* Derive the pattern from the original exposure. Moving a curve or colour
 * slider must not shuffle the grain around in a still preview. */
u32 hm_seed(const u8 *base,int w,int h){
    u32 random=0x5da7d053u;
    for(int i=0;i<w*h*3/2;i+=1753)random=(random^base[i])*16777619u;
    return random;
}
static int process(u8 *gp,int w,int h,const Look *p,int legacy,u32 seed) {
    u8 *base=gp;
    if(!valid(w,h) || !p || !gp || p->size<1 || p->size>4) return 0;
    int off=(77*p->red+150*p->green+29*p->blue)>>8;
    int cu=(-43*p->red-85*p->green+128*p->blue)>>8;
    int cv=(128*p->red-107*p->green-21*p->blue)>>8;
    int gain=256+p->saturation*256/100;
    int8_t blue[256],red[256];
    u8 Y[256];
    for(int i=0;i<256;i++) {
        int dark=255-i,shadow=dark*dark,light=i*i;
        int bias=(p->shadows*shadow+p->highlights*light)>>16;
        int v=clamp(128+(((i-128)*(128+p->contrast))>>7)+p->brightness+bias+off);
        Y[i]=clamp(v+((p->fade*(255-v)+128)>>8));
        blue[i]=(int8_t)(clamp(128+cu-p->warmth+p->tint/2+((p->cool*shadow-p->amber*light)>>17))-128);
        red[i]=(int8_t)(clamp(128+cv+p->warmth+p->tint/2+((p->amber*light-p->cool*shadow)>>17))-128);
    }
    if(w>960)return 0;
#if defined(HM_PREVIEW) || defined(__wasm__)
    const int grain=p->grain,shift=p->size-1;
#else
    (void)legacy;
#endif
    const int xscale=65536/w, yscale=65536/h;
    for(int y=0;y<h;y+=2) {
        u8 *a=gp,*c=gp+w,*b=gp+2*w;
        gp+=w*3;
        int dy=((y-h/2)*yscale)>>8;
        for(int x=0;x<w;x+=2) {
            int mid=(a[x]+a[x+1]+b[x]+b[x+1])>>2;
            c[x]=clamp(128+(((c[x]-128)*gain+128)>>8)+blue[mid]);
            c[x+1]=clamp(128+(((c[x+1]-128)*gain+128)>>8)+red[mid]);
            int v=0;
            if(p->vignette) {
                int dx=((x-w/2)*xscale)>>8;
                v=((dx*dx+dy*dy)*p->vignette)>>15;
            }
#if defined(HM_PREVIEW) || defined(__wasm__)
            if(legacy){
            int n=grain?noise(x>>shift,y>>shift):0;
            a[x]=modulate(Y[a[x]]-v,n,grain);
            a[x+1]=modulate(Y[a[x+1]]-v,grain&&!shift?noise(x+1,y):n,grain);
            b[x]=modulate(Y[b[x]]-v,grain&&!shift?noise(x,y+1):n,grain);
            b[x+1]=modulate(Y[b[x+1]]-v,grain&&!shift?noise(x+1,y+1):n,grain);
            continue;
            }
#endif
            a[x]=clamp(Y[a[x]]-v);a[x+1]=clamp(Y[a[x+1]]-v);
            b[x]=clamp(Y[b[x]]-v);b[x+1]=clamp(Y[b[x+1]]-v);
        }
    }
    if(!legacy && p->grain>0)emulsion(base,w,h,p->grain,p->size,seed);
    return 1;
}
int hm_seeded(u8 *gp,int w,int h,const Look *p,u32 seed){return process(gp,w,h,p,0,seed);}
int hm_apply(u8 *gp,int w,int h,const Look *p){
    if(!gp||!p||!valid(w,h)||w>960)return 0;
    return hm_seeded(gp,w,h,p,p->grain?hm_seed(gp,w,h):0);
}
#if defined(HM_PREVIEW) || defined(__wasm__)
int hm_legacy(u8 *gp,int w,int h,const Look *p){return process(gp,w,h,p,1,0);}
#endif
static inline int luma(int r,int g,int b) {return (77*r+150*g+29*b+128)>>8;}
void hm_from_rgba(const u8 *rgba,u8 *gp,int w,int h) {
    if(!valid(w,h)) return;
    for(int y=0;y<h;y+=2,gp+=w*3)
        for(int x=0;x<w;x+=2) {
            int r=0,g=0,b=0;
            for(int j=0;j<4;j++) {
                const u8 *q=rgba+4*((y+(j>>1))*w+x+(j&1));
                gp[(j>>1)*2*w+x+(j&1)]=luma(q[0],q[1],q[2]);
                r+=q[0];g+=q[1];b+=q[2];
            }
            gp[w+x]=clamp(128+((-43*r-85*g+128*b+512)>>10));
            gp[w+x+1]=clamp(128+((128*r-107*g-21*b+512)>>10));
        }
}
void hm_to_rgba(const u8 *gp,u8 *rgba,int w,int h) {
    if(!valid(w,h)) return;
    for(int y=0;y<h;y+=2,gp+=w*3)
        for(int x=0;x<w;x+=2) {
            int u=gp[w+x]-128,v=gp[w+x+1]-128;
            for(int j=0;j<4;j++) {
                u8 *q=rgba+4*((y+(j>>1))*w+x+(j&1));
                int yy=gp[(j>>1)*2*w+x+(j&1)];
                q[0]=clamp(yy+((359*v+128)>>8));
                q[1]=clamp(yy-((88*u+183*v+128)>>8));
                q[2]=clamp(yy+((454*u+128)>>8));
                q[3]=255;
            }
        }
}
