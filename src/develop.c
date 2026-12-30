#include "pixels.h"
#include "media.h"

/* Compose directly in Generalplus Y, CbCr, Y triplets without a second RGB frame. */
typedef struct { u8 *frame; int w,h; } Image;
static u8 *luma(Image img,int y) { return img.frame+((y>>1)*3+(y&1)*2)*img.w; }
static void rectangle(Image img,int x,int y,int w,int h,unsigned rgb) {
    int r=(rgb>>16)&255,g=(rgb>>8)&255,b=rgb&255;
    u8 value=(77*r+150*g+29*b+128)>>8;
    u8 cb=limit(128+((-43*r-85*g+128*b)>>8),0,255);
    u8 cr=limit(128+((128*r-107*g-21*b)>>8),0,255);
    int end=limit(x+w,0,img.w),bottom=limit(y+h,0,img.h);
    int x0=limit(x,0,img.w),y0=limit(y,0,img.h);
    for(int j=y0;j<bottom;j++) {
        u8 *p=luma(img,j);
        for(int i=x0;i<end;i++) p[i]=value;
        if(j&1) continue;
        for(int i=x0&~1;i<end;i+=2) { p[img.w+i]=cb; p[img.w+i+1]=cr; }
    }
}
static void caption(Image img,int x,int y,const char *s,int scale,u32 rgb) {
    for(;*s;s++,x+=scale*6) for(int j=0;j<7;j++) {
        u8 bits=glyph((unsigned char)*s,j);
        for(int i=0;i<5;i++) if(bits&(16>>i)) rectangle(img,x+scale*i,y+scale*j,scale,scale,rgb);
    }
}
static void frame(Image img,int x,int y,int w,int h,int r,u32 color) {
    rectangle(img,x,y,w,r,color); rectangle(img,x,y+h-r,w,r,color);
    rectangle(img,x,y,r,h,color); rectangle(img,x+w-r,y,r,h,color);
}
static void decoration(Image img,int mode) {
    int w=img.w,h=img.h,u=w/100;
    const unsigned ink=0x251936,paper=0xfff2c4,cream=0xfff8df;
    if(mode==4) {
        rectangle(img,0,0,w,u*4,ink); rectangle(img,0,h-u*4,w,u*4,ink);
        for(int x=u;x<w;x+=5*u) {
            rectangle(img,x,u,3*u,2*u,paper); rectangle(img,x,h-3*u,3*u,2*u,paper);
        }
        frame(img,0,0,w,h,u,ink);
        caption(img,u*2,h-u*7,"135",2,paper);
        caption(img,w-u*8,u*5,"35MM",2,paper);
    } else if(mode==5) {
        frame(img,0,0,w,h,u,0x908cc7);
        frame(img,u,u,w-u*2,h-u*2,2,ink);
        rectangle(img,u,u,w-2*u,4*u,0x433982);
        caption(img,2*u,2*u,"PICTURE.JPG",2,cream);
        for(int i=1;i<4;i++) {
            rectangle(img,w-u*(1+4*i),u+4,3*u,3*u,0x908cc7);
            frame(img,w-u*(1+4*i),u+4,3*u,3*u,2,paper);
        }
        caption(img,w-u*4-2,2*u,"X",2,ink);
        rectangle(img,w-u*17,h-u*12,u*2,u*5,ink);
        for(int j=0;j<u*5;j++) rectangle(img,w-u*17,h-u*12+j,j+1,1,cream);
    } else if(mode==6) {
        const u32 colors[]={0x66ff9d,0xbd0463,0xf7c233,0x4c89ee};
        for(int i=0;i<8;i++) {
            int x=i<4?4*u:w-4*u,y=(7+20*(i%4))*u;
            for(int j=-4;j<=4;j++) {
                int k=j<0?-j:j;
                int a=(k<2?4-k:k==2?1:0);
                rectangle(img,x-a*4-4,y+j*4,8*a+12,6,cream);
                rectangle(img,x-a*4,y+j*4,8*a+4,4,colors[i%4]);
            }
        }
        rectangle(img,u*7,u*3,9*u,9*u,0xf7c233);
        rectangle(img,u*9,u*5,u,2*u,ink); rectangle(img,u*13,u*5,u,2*u,ink);
        rectangle(img,u*9,u*9,u*5,u,ink);
        rectangle(img,u*8,u*8,u,u,ink); rectangle(img,u*14,u*8,u,u,ink);
    } else if(mode==7) {
        frame(img,0,0,w,h,6,paper);
        for(int i=0;i<4;i++) {
            rectangle(img,6,h-u*(7-i),u*(25-2*i),u,(u32[]){0x691d8c,0xbd0463,0xe66d19,0xf7c233}[i]);
        }
        caption(img,3*u,3*u,"1987",u,ink);
        caption(img,3*u-3,3*u-3,"1987",u,cream);
    }
}
static void pixelize(Image img,int mode) {
    const u32 colors[]={0xff3056,0x639cff,0xffd051,0xe2dfd8};
    for(int y=0;y<img.h;y+=8) for(int x=0;x<img.w;x+=8) {
        int sum=0;
        for(int j=0;j<8;j++) {
            u8 *row=luma(img,y+j)+x;
            for(int i=0;i<8;i++) sum+=row[i];
        }
        int value=sum>>6;
        int threshold=((x^y)&8)?119:139;
        rectangle(img,x,y,8,8,value<threshold?0x23182c:colors[mode-8]);
    }
}
void shutter(Shot *shot,const Camera *camera,u8 profile,bool dark) {
    const Settings *s=&camera->settings;
    int mode=active_index(s);
    *shot=(Shot){
        .time=camera->now,.settings=s,.profile=profile,
        .width=s->prefs.detail && (!mode || mode>=ORIGINALS)?960:800,
        .battery=camera->battery<0?255:camera->battery,
        .raw=camera->card && s->prefs.raw,
        .flash=s->prefs.flash==FLASH_ON || (dark && s->prefs.flash==FLASH_AUTO)
    };
}
void apply_stamp(const Shot *shot,u8 *gp,unsigned width,unsigned height,bool video) {
    const Preferences *p=&shot->settings->prefs;
    if(video?!p->video_stamp:!p->photo_stamp) return;
    char s[20];
    if(!stamp(s,shot->time,p->order,video || p->photo_stamp==STAMP_TIME)) return;
    Image image={gp,width,height};
    int scale=width>=1200?4:3;
    int x=(int)width-text_width(s)*scale-6*scale,y=(int)height-14*scale;
    int i=active_index(shot->settings);
    if(!video && i==4) y-=36;
    caption(image,x+2,y+2,s,scale,0x201321);
    caption(image,x,y,s,scale,0xffc248);
}
static bool effects(const Settings *s,u8 *gp,int w,int h) {
    int mode=active_index(s);
    Image image={gp,w,h};
    if(mode>=ORIGINALS) {
        const Film *f=s->films+mode-ORIGINALS;
        if(!hm_grade(gp,w,h,&f->look,&f->extra)) return false;
    } else if(mode>=1 && mode<=3) {
        Look look={.size=1,.warmth=mode==1?16:mode==2?-16:0,.saturation=mode==3?-100:5};
        if(!hm_apply(gp,w,h,&look)) return false;
    } else if(mode>=8) pixelize(image,mode);
    else if(mode>=4) decoration(image,mode);
    return true;
}
static u16 lcd_colour(int l,int u,int v) {
    int r=limit(l+((359*v+128)>>8),0,255);
    int g=limit(l-((88*u+183*v+128)>>8),0,255);
    int b=limit(l+((454*u+128)>>8),0,255);
    return (r>>3)*2048+(g>>2)*32+(b>>3);
}
/* A film simulation is only visible on 106 x 80 LCD pixels. Collapse
 * 224 x 168 into 112 x 84 in place before evaluating the 56 controls.
 * Each input group has two GP tiles in each direction. Finish consuming
 * row zero before chroma overwrites the second half of its luma. */
static void reduce_luma(u8 *out,const u8 *src) {
    for(int x=0;x<PREVIEW_W;x+=2) {
        int a=src[x]+src[x+1],b=src[x+2*PREVIEW_W]+src[x+2*PREVIEW_W+1];
        out[x/2]=(a+b+2)>>2;
    }
}
static bool simulation_preview(const Film *film,u8 *gp,u16 *view,Scratch *scratch) {
    enum { W=PREVIEW_W/2,H=PREVIEW_H/2 };
    Look look=film->look;
    if(!scratch || look.size<1 || look.size>4) return false;
    /* Retain the local colour difference discarded by chroma subsampling.
     * RAW unpacking is over, so that buffer can be reused. No extra frame. */
    _Static_assert(sizeof(Scratch)>=2*W*H,"Chroma differences must fit");
    u8 *detail=(u8*)scratch;
    int gain=256+look.saturation*256/100;
    for(int row=0;row<H/2;row++) {
        const u8 *in=gp+6*PREVIEW_W*row;
        u8 *out=gp+3*W*row;
        reduce_luma(out,in);
        const u8 *uv=in+PREVIEW_W;
        for(int x=0;x<W;x+=2) for(int j=0;j<2;j++) {
            int k=2*x+j;
            int a=uv[k]+uv[k+2],b=uv[k+3*PREVIEW_W]+uv[k+3*PREVIEW_W+2];
            int average=(a+b+2)>>2;
            out[W+x+j]=average;
            if(gain) {
                u8 *d=detail+4*W*row+k;
                d[0]=limit(128+uv[k]-average,0,255);
                d[2]=limit(128+uv[k+2]-average,0,255);
                d[2*W]=limit(128+uv[k+3*PREVIEW_W]-average,0,255);
                d[2*W+2]=limit(128+uv[k+3*PREVIEW_W+2]-average,0,255);
            }
        }
        reduce_luma(out+2*W,in+3*PREVIEW_W);
    }
    /* RMS retained by a 9x9 average of the four original grain fields,
     * measured on a uniform midtone. The actual photo uses full strength. */
    static const u8 density[]={34,53,79,112};
    look.grain=(look.grain*density[look.size-1]+128)>>8;
    if(!hm_grade(gp,W,H,&look,&film->extra)) return false;
    for(int y=0;y<LCD_H;y++) {
        unsigned row=(2*y+1)*H/(2*LCD_H);
        const u8 *pair=gp+(row>>1)*3*W;
        for(int x=0;x<VIEW_W;x++) {
            unsigned k=(2*x+1)*W/(2*VIEW_W);
            int l=pair[k+2*W*(row&1)];
            int u=pair[W+(k&~1u)]-128,v=pair[W+(k|1u)]-128;
            if(gain) {
                const u8 *d=detail+2*(row*W+k);
                u=limit(u+(((d[0]-128)*gain+128)>>8),-128,127);
                v=limit(v+(((d[1]-128)*gain+128)>>8),-128,127);
            }
            view[y*VIEW_W+x]=lcd_colour(l,u,v);
        }
    }
    return true;
}
bool compose_preview(const Settings *settings,u8 *gp,u16 *view,Scratch *scratch) {
    if(!gp || !view) return false;
    if(settings) {
        int mode=active_index(settings);
        if(mode>=ORIGINALS) return simulation_preview(settings->films+mode-ORIGINALS,gp,view,scratch);
        if(!effects(settings,gp,PREVIEW_W,PREVIEW_H)) return false;
    }
    for(int y=0;y<LCD_H;y++) {
        unsigned row=(2*y+1)*PREVIEW_H/(2*LCD_H);
        const u8 *pair=gp+(row>>1)*3*PREVIEW_W;
        for(int x=0;x<VIEW_W;x++) {
            unsigned k=(2*x+1)*PREVIEW_W/(2*VIEW_W);
            /* Keep all four luma sites contributing to this chroma tile. */
            k&=~1u;
            int l=(pair[k]+pair[k+1]+pair[k+2*PREVIEW_W]+pair[k+2*PREVIEW_W+1]+2)>>2;
            int u=pair[PREVIEW_W+k]-128,v=pair[PREVIEW_W+k+1]-128;
            view[y*VIEW_W+x]=lcd_colour(l,u,v);
        }
    }
    return true;
}
bool develop(Shot *shot,const u8 *raw,u8 *gp,Scratch *scratch) {
    int w=shot->width,h=3*w/4;
    if(!hm_raw(raw,gp,w,scratch)) return false;
    /* Bind both originals to the same exposure. No wall-clock entropy or
     * secrets required. These four independent fingerprints only guard
     * against accidental mix-ups when a file number is reused. */
    for(unsigned part=0;part<4;part++) {
        const unsigned n=SENSOR_BYTES/4;
        shot->identity[part]=fingerprint(raw+part*n,n);
    }
    shot->identity[0]^=shot->time.year*10000u+shot->time.month*100u+shot->time.day;
    shot->identity[1]^=shot->time.hour*3600u+shot->time.minute*60u+shot->time.second;
    shot->identity[2]^=shot->settings->active;
    shot->identity[3]^=shot->width;
    if(!effects(shot->settings,gp,w,h)) return false;
    apply_stamp(shot,gp,w,h,false);
    return true;
}
