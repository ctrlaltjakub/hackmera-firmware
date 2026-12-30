#include "usb.h"

/* There is no flash or filesystem operation on this channel. Only a
 * complete, ordered transfer can be offered for local review on detach.
 * A stored card file is never accepted as permission to install. */
void usb_discard(Usb *u) {
    Download *d=&u->transfer;
    d->length=d->received=d->checksum=0;
    d->stage=RECEIVE_IDLE;
    clear(d->request,sizeof d->request);
}
static bool available(const Usb *u) {
    const UsbDisk *d=&u->disk;
    return u->camera->attached && u->camera->mode==USB_CARD && u->camera->card &&
        u->camera->sensor_ready && u->camera->battery==3 && !d->halt && !d->stopped &&
        !d->ejected && d->card && d->card->owner==COMPUTER_ACCESS && !d->card->unsafe &&
        !d->card->readonly && d->session==d->card->session && u->info.confirmed_boot &&
        u->info.sequence && u->info.build;
}
static int information(const Usb *u,u8 *p) {
    const Download *d=&u->transfer;
    bytes(p,"HMA1",4);
    store32(p+4,u->info.sequence);
    store32(p+8,u->info.build);
    store16(p+12,d->target.board);
    store16(p+14,d->target.sensor);
    store16(p+16,d->target.display);
    store16(p+18,d->target.flash_kib);
    store16(p+20,FW_ABI);
    p[22]=d->stage;
    p[23]=available(u);
    store32(p+24,d->length);
    store32(p+28,d->received);
    store32(p+32,read32(d->request+12));
    store32(p+36,u->card_receipt);
    bytes(p+40,d->request+20,16);
    store32(p+56,d->checksum);
    store32(p+60,usb_checksum(p,60));
    return 64;
}
int usb_download(Usb *u,const u8 setup[8],const u8 *p,u8 *result) {
    Download *d=&u->transfer;
    if(!d->buffer || u->webcam || !d->target.board || d->target.board!=u->info.board ||
       !d->target.sensor || d->target.sensor!=u->info.sensor) return -1;
    unsigned op=setup[1],length=read16(setup+6),block=read16(setup+4);
    if(setup[0]==0xc0 && op==0x49 && !block && length==64) return information(u,result);
    if(setup[0]!=0x40 || !p) return -1;
    if(op==0x53 && !block && length==40 && d->stage && same(d->request,p,40)) {
        usb_discard(u);
        return 0;
    }
    if(!available(u)) return -1;
    if(op==0x50 && !block && length==40 && !d->stage && same(p,"HMUP",4) &&
       read32(p+4)==u->info.sequence && read32(p+8)==u->info.build &&
       read32(p+12)>u->info.build && read32(p+36)==usb_checksum(p,36)) {
        u32 n=read32(p+16);
        if(n<4096+FW_HEADER || n>FW_MAX+FW_HEADER || n%4 ||
           !(read32(p+20)|read32(p+24)|read32(p+28)|read32(p+32))) return -1;
        bytes(d->request,p,40);
        d->length=n;
        d->stage=RECEIVING;
        return 0;
    }
    if(op==0x51 && d->stage==RECEIVING && block*FW_FRAGMENT==d->received &&
       length>16 && length<=512 && same(p,d->request+20,16)) {
        u32 left=d->length-d->received;
        u32 n=left>FW_FRAGMENT?FW_FRAGMENT:left;
        if(n+16!=length || (!block && (!same(p+16,"HMX1",4) ||
            read32(p+24)!=read32(d->request+12) || read32(p+28)!=d->length-FW_HEADER))) return -1;
        bytes(d->buffer+d->received,p+16,n);
        d->received+=n;
        if(d->received==d->length) {
            d->checksum=usb_checksum(d->buffer,d->length);
            d->stage=RECEIVED;
        }
        return 0;
    }
    if(op==0x52 && !block && length==44 && d->stage==RECEIVED &&
       same(d->request,p,40) && read32(p+40)==d->checksum) {
        d->stage=PRESENT_TO_OWNER;
        return 0;
    }
    return -1;
}
