/* Extended controls operate on the native 4:2:0 buffer. All coefficients are
 * fixed point, with work skipped for neutral groups. No additional frame. */
#include "film.h"
#ifdef HM_REMOTE_CANDIDATE
union GradeWork *hm_grade_workspace;
#endif
static int sat(int n){return n<0?0:n>255?255:n;}
static int abs_i(int x){return x<0?-x:x;}
static int bound(int x,int a,int b){return x<a?a:x>b?b:x;}
static int yoff(int y,int w){return (y/2)*3*w+(y&1)*2*w;}
static void detail(u8 *q,int w,int h,const Extra *e){
    /* 3-row ring preserves the unmodified neighbourhood. */
#ifdef HM_REMOTE_CANDIDATE
    u8 (*lines)[960]=hm_grade_work.lines;
#else
    static u8 lines[3][960];
#endif
    for(int y=0;y<2;y++)for(int x=0;x<w;x++)lines[y][x]=q[yoff(y,w)+x];
    for(int y=1;y<h-1;y++){
        u8 *a=lines[(y-1)%3],*b=lines[y%3],*c=lines[(y+1)%3];
        u8 *out=q+yoff(y,w);
        for(int x=0;x<w;x++)c[x]=q[yoff(y+1,w)+x];
        for(int x=1;x<w-1;x++){
            int d=b[x]-((a[x]+b[x-1]+b[x+1]+c[x]+2)>>2);
            int k=bound(e->sharp-(abs_i(d)<16?e->denoise:0),-64,64);
            int mid=128-abs_i(b[x]-128);
            int contrast=0;
            if(e->clarity && x>=4 && x<w-4)
                contrast=(b[x]-((b[x-4]+b[x+4]+a[x]+c[x]+2)>>2))*mid*e->clarity>>13;
            int fine=(bound(d,-12,12)*e->texture)>>6;
            out[x]=sat(b[x]+(k*d>>6)+contrast+fine);
        }
    }
    /* Smooth chroma speckle without smearing colour across hard edges.
       Reuse the three luma rows after the luminance pass. */
    if(e->denoise>0){
        for(int y=0;y<2;y++)for(int x=0;x<w;x++)lines[y][x]=q[(3*y+1)*w+x];
        for(int y=1;y<h/2-1;y++){
            u8 *a=lines[(y-1)%3],*b=lines[y%3],*c=lines[(y+1)%3];
            u8 *out=q+(3*y+1)*w;
            for(int x=0;x<w;x++)c[x]=out[x+3*w];
            for(int x=2;x<w-2;x++){
                int delta=((a[x]+c[x]+b[x-2]+b[x+2]+2)>>2)-b[x];
                if(abs_i(delta)<24)out[x]=b[x]+((delta*e->denoise+32)>>6);
            }
        }
    }
}
/* 24 hue steps around a standard RGB colour wheel in native Cb/Cr. */
static void tone(int hue,int strength,int *u,int *v){
    static const int cb[]={-43,-128,-85,43,128,85,-43};
    static const int cr[]={128,21,-107,-128,-21,107,128};
    int a=bound(hue,0,23),i=a>>2,t=a&3;
    *u=(cb[i]*(4-t)+cb[i+1]*t)*strength>>10;
    *v=(cr[i]*(4-t)+cr[i+1]*t)*strength>>10;
}
static void split(u8 *gp,int w,int h,const Extra *e){
    int su,sv,hu,hv;
    tone(e->shadow_hue,e->shadow_tone,&su,&sv);
    tone(e->light_hue,e->light_tone,&hu,&hv);
    for(int y=0;y<h;y+=2,gp+=w*3)for(int x=0;x<w;x+=2){
        int l=(gp[x]+gp[x+1]+gp[x+w*2]+gp[x+w*2+1]+2)>>2;
        int b=bound(l+e->balance,0,255),d=255-b;
        gp[x+w]=sat(gp[x+w]+((su*d*d+hu*b*b)>>16));
        gp[x+w+1]=sat(gp[x+w+1]+((sv*d*d+hv*b*b)>>16));
    }
}
static void colour(u8 *gp,int w,int h,const Extra *e,int mixer){
    /* Estimate hue from chroma alone. Each 60 degree RGB sector is 64 units.
     * Midway knots split reds/oranges/yellows and blues/purples/magentas. */
    static const u16 steps[]={0,32,64,128,192,256,288,320,384};
#ifdef HM_REMOTE_CANDIDATE
    u16 *inv=hm_grade_work.inv;
#else
    static u16 inv[512];
#endif
    if(mixer)for(int i=1;i<512;i++)inv[i]=16384/i;
    for(int y=0;y<h;y+=2,gp+=w*3)for(int x=0;x<w;x+=2){
        int u=gp[x+w]-128,v=gp[x+w+1]-128;
        int mag=abs_i(u)+abs_i(v);
        int gain=256+((e->vibrance*(128-bound(mag,0,128)))>>6);
        int turn=0;
        if(mixer&&mag>2){
            int r=(359*v)>>8,g=(-88*u-183*v)>>8,b=(454*u)>>8;
            int lo=r<g?r:g;lo=b<lo?b:lo;
            int hi=r>g?r:g;hi=b>hi?b:hi;
            int d=bound(hi-lo,1,511);
            int hue=r==hi?((g-b)*inv[d]>>8):g==hi?128+((b-r)*inv[d]>>8):256+((r-g)*inv[d]>>8);
            if(hue<0)hue+=384;
            int i=0;while(i<7&&hue>=steps[i+1])i++;
            int t=(hue-steps[i])*(steps[i+1]-steps[i]==32?2:1);
            const int8_t *a=e->mix[i],*z=e->mix[(i+1)&7];
            turn=(a[0]*(64-t)+z[0]*t)*9>>8;
            gain+=(a[1]*(64-t)+z[1]*t)>>5;
            int l=(a[2]*(64-t)+z[2]*t)*bound(mag,0,48)>>12;
            gp[x]=sat(gp[x]+l);gp[x+1]=sat(gp[x+1]+l);
            gp[2*w+x]=sat(gp[2*w+x]+l);gp[2*w+x+1]=sat(gp[2*w+x+1]+l);
        }
        gain=bound(gain,0,640);
        int cosine=128-(turn*turn>>8);
        gp[w+x]=sat(128+(((u*cosine+v*turn)*gain+16384)>>15));
        gp[w+x+1]=sat(128+(((v*cosine-u*turn)*gain+16384)>>15));
    }
}
int hm_grade(u8 *gp,int w,int h,const Look *look,const Extra *e){
    if(!gp||!look||!e||!((w==800&&h==600)||(w==960&&h==720)))return 0;
    u32 seed=look->grain?hm_seed(gp,w,h):0;
    int mixer=0;
    for(int i=0;i<8;i++)for(int j=0;j<3;j++)mixer|=e->mix[i][j];
    if(e->sharp||e->clarity||e->denoise||e->texture)detail(gp,w,h,e);
    if(e->vibrance||mixer)colour(gp,w,h,e,mixer);
    if(e->exposure||e->black||e->white||e->mid||e->toe||e->shoulder){
        static const int gain[]={32,40,51,64,81,102,128,161,203,256,323,406,512,645,813,1024,1290,1625,2048};
        u8 curve[256];int factor=gain[bound(e->exposure,-9,9)+9];
        for(int i=0;i<256;i++){
            int l=(i*factor+128)>>8,sh=bound(64-l,0,64),hi=bound(l-191,0,64);
            l+=((255-i)*e->black+i*e->white)>>8;
            l+=(i*(255-i)*e->mid)>>14;
            l+=((e->toe*sh*sh-e->shoulder*hi*hi)>>13);
            curve[i]=sat(l);
        }
        for(int y=0;y<h;y++){
            u8 *p=gp+yoff(y,w);
            for(int x=0;x<w;x++){
                p[x]=curve[p[x]];
            }
        }
    }
    int ok=hm_seeded(gp,w,h,look,seed);
    if(ok&&(e->shadow_tone||e->light_tone))split(gp,w,h,e);
    return ok;
}
