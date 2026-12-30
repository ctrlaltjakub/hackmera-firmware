#include "playback.h"
#include "tjpgd.h"
static size_t input(JDEC *jd,u8 *dst,size_t bytes) {
    Decoder *d=jd->device;
    u32 n=bytes>d->end-d->pos?d->end-d->pos:bytes;
    if(!n) return 0;
    Stream f=d->file;
    if(dst?!f.read(f.context,dst,n):!f.seek(f.context,d->pos+n)) return 0;
    d->pos+=n;
    return n;
}
static u32 ceiling(u32 a,u32 b) { return (a+b-1)/b; }
static int output(JDEC *jd,void *block,JRECT *area) {
    Decoder *d=jd->device;
    const u16 *pixels=block;
    if(area->left>area->right || area->top>area->bottom) return 0;
    u32 pitch=area->right-area->left+1;
    u32 end_x=ceiling((area->right+1)*d->w,d->src_w);
    u32 end_y=ceiling((area->bottom+1)*d->h,d->src_h);
    u32 start=ceiling(area->left*d->w,d->src_w);
    for(u32 y=ceiling(area->top*d->h,d->src_h);y<d->h && y<end_y;y++) {
        unsigned row=(y*d->src_h/d->h-area->top)*pitch;
        u16 *target=d->out+(y+d->y)*VIEW_W+d->x;
        for(u32 x=start;x<d->w && x<end_x;x++)
            target[x]=pixels[row+(x*d->src_w/d->w-area->left)];
    }
    return 1;
}
bool lcd_jpeg(Decoder *d,Stream f,u32 offset,u32 size,u16 pixels[VIEW_W*LCD_H]) {
    if(!f.read || !f.seek || !d || !pixels || size<4 || size>16*1024*1024 ||
       offset>0xffffffffu-size || !f.seek(f.context,offset)) return false;
    d->file=f; d->pos=offset; d->end=offset+size; d->out=pixels;
    JDEC jd;
    if(jd_prepare(&jd,input,d->arena,sizeof d->arena,d)!=JDR_OK ||
       !jd.width || !jd.height || jd.width>4096 || jd.height>4096) return false;
    d->w=limit((u32)LCD_H*jd.width/jd.height,1,VIEW_W);
    d->h=limit((u32)VIEW_W*jd.height/jd.width,1,LCD_H);
    d->x=(VIEW_W-d->w)/2; d->y=(LCD_H-d->h)/2;
    unsigned shift=0;
    while(shift<3 && ((u32)jd.width>>(shift+1))>=d->w && ((u32)jd.height>>(shift+1))>=d->h) ++shift;
    d->src_w=jd.width>>shift; d->src_h=jd.height>>shift;
    clear(pixels,VIEW_W*LCD_H*2);
    return jd_decomp(&jd,output,shift)==JDR_OK;
}
