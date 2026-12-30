#include "usb.h"

_Static_assert(sizeof(((Remote *)0)->image)==REMOTE_PAGES*REMOTE_BYTES,"Screen size");

void remote_reset(Remote *r) {
    if(!r) return;
    r->valid=false;
    if(r->result==REMOTE_PENDING) r->result=REMOTE_CHANGED;
}
static u32 next(u32 n) { return n==0xffffffffu?1:n+1; }

static int latch(Remote *r,const Camera *c,u8 *out) {
    if(!r->session || !r->lcd) return -1;
    bytes(r->image,r->lcd,sizeof r->image);
    r->mode=c->mode;
    r->stamp=r->clock;
    r->frame=next(r->frame);
    r->valid=true;
    if(r->result!=REMOTE_PENDING) r->interrupted=r->locked;
    clear(out,64);
    bytes(out,"HMR1",4);
    store32(out+4,r->session);
    store32(out+8,r->frame);
    store32(out+12,usb_checksum((const u8*)r->image,sizeof r->image));
    store16(out+16,1);
    store16(out+18,LCD_W);
    store16(out+20,LCD_H);
    out[22]=c->mode;
    out[23]=r->locked;
    store32(out+24,r->clock);
    store32(out+28,r->command);
    out[32]=r->result;
    out[33]=(c->battery>=0 && c->battery<=3)?c->battery:255;
    out[34]=c->card|(c->sensor_ready<<1);
    store32(out+60,usb_checksum(out,60));
    return 64;
}
static int enqueue(Remote *r,const u8 *p) {
    if(!r->valid || !p || r->result==REMOTE_PENDING ||
       !same(p,"HMK1",4) || read32(p+4)!=r->session || read32(p+8)!=r->frame ||
       read32(p+12)!=next(r->command) || p[16]>=KEYS || p[17]>1 ||
       p[18]!=r->mode || p[19] || read32(p+20)!=usb_checksum(p,20)) return -1;
    r->issued=r->stamp;
    r->expected=r->mode;
    r->button=p[16];
    r->held=p[17];
    r->command=read32(p+12);
    r->result=REMOTE_PENDING;
    r->valid=false;
    return 0;
}
int remote_control(Remote *r,const Camera *c,const u8 s[8],
                   const u8 *payload,u8 *out,unsigned cap) {
    unsigned value=read16(s+2),index=read16(s+4),length=read16(s+6);
    if(s[0]==0xc0 && s[1]==REMOTE_INFO && value==1 && !index && length==64 && cap>=64)
        return latch(r,c,out);
    if(s[0]==0xc0 && s[1]==REMOTE_PAGE && length==REMOTE_BYTES && cap>=REMOTE_BYTES &&
       r->valid && value==(u16)r->frame && index<REMOTE_PAGES) {
        bytes(out,(const u8 *)r->image+index*REMOTE_BYTES,REMOTE_BYTES);
        return REMOTE_BYTES;
    }
    if(s[0]==0x40 && s[1]==REMOTE_KEY && value==1 && !index && length==24)
        return enqueue(r,payload);
    return -1;
}
