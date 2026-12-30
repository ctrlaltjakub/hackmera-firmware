/* USB mass storage Bulk-Only Transport. One removable 512-byte block device.
 * Full length and direction checks precede any operation that changes media. */
#include "usb_disk.h"

static u16 be16(const u8 *p) { return p[0]<<8|p[1]; }
static u32 be32(const u8 *p) { return (u32)be16(p)<<16|be16(p+2); }
static void big(u8 *p,u32 x) { p[0]=x>>24; p[1]=x>>16; p[2]=x>>8; p[3]=x; }

static bool present(const UsbDisk *d) {
    Volume *v=d->card;
    return v && v->owner==COMPUTER_ACCESS && v->session==d->session && v->io.present(v->io.user);
}
static bool protected(const UsbDisk *d) { return d->card->readonly || d->card->unsafe; }
static void interrupt_write(UsbDisk *d) {
    if(d->phase==BOT_OUT && d->done>=512 && d->session==d->card->session) {
        d->card->unsafe=true;
        storage_flush(d->card);
    }
}
bool disk_attach(UsbDisk *d,Volume *card,unsigned packet) {
    if(!d || !card || (packet!=64 && packet!=512) || !storage_host(card)) return false;
    clear(d,sizeof *d);
    d->phase=BOT_COMMAND;
    d->card=card;
    d->session=card->session;
    d->packet=packet;
    return true;
}
bool disk_detach(UsbDisk *d) {
    if(!d || !d->card) return false;
    interrupt_write(d);
    Volume *v=d->card;
    bool live=present(d);
    clear(d,sizeof *d);
    return live && storage_return(v,true);
}
void disk_reset(UsbDisk *d,bool bus) {
    if(!d || !d->card) return;
    interrupt_write(d);
    d->phase=BOT_COMMAND;
    d->left=d->done=0;
    d->clear_sense=false;
    if(bus) {
        d->halt=0;
        d->prevented=false;
    }
}
void disk_clear_halt(UsbDisk *d,unsigned pipe) {
    if(d->phase!=BOT_RESET && (pipe==HALT_IN || pipe==HALT_OUT)) d->halt&=~pipe;
}

static bool fail(UsbDisk *d,u8 key,u8 asc,u8 qualifier) {
    d->key=key;
    d->asc=asc;
    d->ascq=qualifier;
    d->status=1;
    return false;
}
static bool ready(UsbDisk *d) {
    if(!present(d) || d->ejected) return fail(d,2,0x3a,0);
    if(d->stopped) return fail(d,2,4,2);
    return true;
}
static bool synchronize(UsbDisk *d) {
    return storage_flush(d->card) || fail(d,3,0x0c,2);
}
static bool invalid(UsbDisk *d) { return fail(d,5,0x24,0); }
static bool inquiry(UsbDisk *d,const u8 *c,u32 *size) {
    u8 *p=d->block;
    if(c[1]&~1) return invalid(d);
    if(c[1]&1) {
        if(c[2]) return invalid(d);
        p[3]=1; /* Supported VPD pages. No serial number or owner data. */
        *size=5;
    } else {
        if(c[2]) return invalid(d);
        p[1]=0x80; p[2]=5; p[3]=2; p[4]=31;
        bytes(p+8,"Hackmera",8);
        bytes(p+16,"Camera SD       ",16);
        bytes(p+32,"0001",4);
        *size=36;
    }
    if(*size>be16(c+3)) *size=be16(c+3);
    return true;
}
static bool sense_mode(UsbDisk *d,const u8 *c,u32 *size) {
    bool ten=c[0]==0x5a;
    u8 page=c[2]&63;
    unsigned alloc=ten?be16(c+7):c[4];
    unsigned header=ten?8:4;
    if(c[3] || (c[2]>>6)==3 || (page!=0x3f && page!=0x08 && page!=0x00)) return invalid(d);
    u8 *p=d->block;
    *size=header;
    if(page!=0) {
        p[header]=8; p[header+1]=18; /* Write cache disabled. */
        *size+=20;
    }
    p[ten?1:0]=*size-(ten?2:1);
    p[ten?3:2]=protected(d)?0x80:0;
    if(*size>alloc) *size=alloc;
    return true;
}
static bool range(UsbDisk *d,const u8 *c,u32 blocks) {
    u32 first=be32(c+2);
    if(!blocks) return true;
    if(first>=d->card->io.count || blocks>d->card->io.count-first)
        return fail(d,5,0x21,0);
    d->sector=first;
    return true;
}
/* Parse the command without committing side effects. +1 sends, -1 receives. */
static int plan(UsbDisk *d,const u8 *c,unsigned length,u32 *amount) {
    u8 *p=d->block;
    u32 blocks;
    unsigned need=c[0]<0x20?6:c[0]<0x60?10:c[0]>=0x80 && c[0]<0xa0?16:12;
    if(length<need) { invalid(d);return 0; }
    clear(p,sizeof d->block);
    switch(c[0]) {
    case 0x03:
        if(c[1]&1) {
            p[0]=0x72;p[1]=d->key;p[2]=d->asc;p[3]=d->ascq;
            *amount=c[4]<8?c[4]:8;
        } else {
            p[0]=0x70;p[2]=d->key;p[7]=10;p[12]=d->asc;p[13]=d->ascq;
            *amount=c[4]<18?c[4]:18;
        }
        d->clear_sense=true;
        return 1;
    case 0x12: inquiry(d,c,amount);return 1;
    case 0x1b: case 0x1e: return 0;
    case 0xa0: /* Report LUNs. */
        if(be32(c+6)<16 || c[2]>2) { invalid(d);return 0; }
        p[3]=c[2]==1?0:8;
        *amount=8+p[3];
        return 1;
    }
    if(!ready(d)) return 0;
    switch(c[0]) {
    case 0x00: case 0x35: return 0;
    case 0x1a: case 0x5a: sense_mode(d,c,amount);return 1;
    case 0x23:
        p[3]=8; big(p+4,d->card->io.count);p[8]=2;p[10]=2;
        *amount=be16(c+7)<12?be16(c+7):12;
        return 1;
    case 0x25:
        if(be32(c+2) || c[8]) {invalid(d);return 0;}
        big(p,d->card->io.count-1);big(p+4,512);*amount=8;return 1;
    case 0x9e:
        if(c[1]!=16 || be32(c+2) || be32(c+6) || c[14]) {invalid(d);return 0;}
        big(p+4,d->card->io.count-1);big(p+8,512);
        *amount=be32(c+10)<32?be32(c+10):32;
        return 1;
    case 0x28: case 0xa8: case 0x2a: case 0xaa:
        blocks=c[0]&0x80?be32(c+6):be16(c+7);
        if(c[1]&~0x18 || blocks>0x7fffff) {invalid(d);return 0;}
        if(!range(d,c,blocks)) return 0;
        d->reading=!(c[0]&2);
        if(!d->reading && protected(d)) {fail(d,7,0x27,0);return 0;}
        *amount=blocks*512;
        return d->reading?1:-1;
    default: fail(d,5,0x20,0);return 0;
    }
}
static void execute(UsbDisk *d,const u8 *c) {
    switch(c[0]) {
    case 0x35: if(range(d,c,be16(c+7))) synchronize(d); break;
    case 0x1e:
        if(c[4]&~1) invalid(d);
        else d->prevented=c[4]&1;
        break;
    case 0x1b:
        if(c[4]&~3) { invalid(d);break; }
        if(c[4]==2 && d->prevented) {fail(d,5,0x53,2);break;}
        if(!present(d)) { fail(d,2,0x3a,0);break; }
        if(!(c[4]&1) && !synchronize(d)) break;
        if(c[4]&2) d->ejected=!(c[4]&1);
        d->stopped=!(c[4]&1);
        break;
    }
}
static void finish(UsbDisk *d,unsigned pipe) {
    d->phase=BOT_STATUS;
    if(d->residue) d->halt|=pipe;
}
static bool reset_required(UsbDisk *d) {
    interrupt_write(d);
    d->phase=BOT_RESET;
    d->halt=HALT_IN|HALT_OUT;
    return false;
}
static bool command(UsbDisk *d,const u8 *p,unsigned n) {
    if(n!=31 || read32(p)!=0x43425355 || p[12]&127 || p[13] || !p[14] || p[14]>16)
        return reset_required(d);
    d->tag=read32(p+4);
    d->residue=read32(p+8);
    d->done=d->left=d->status=0;
    d->reading=d->clear_sense=false;
    int host=d->residue==0?0:p[12]?1:-1;
    unsigned pipe=host==1?HALT_IN:HALT_OUT;
    u32 wanted=0;
    int dir=plan(d,p+15,p[14],&wanted);
    if(d->status) { finish(d,pipe);return true; }
    if(!wanted) dir=0;
    if(dir && (host!=dir || d->residue<wanted)) {
        d->status=2;
        finish(d,pipe);
    } else if(!dir) {
        if(host==0) execute(d,p+15);
        else if(p[15]==0x1b || p[15]==0x1e) invalid(d);
        finish(d,pipe);
    } else {
        d->left=wanted;
        d->phase=dir==1?BOT_IN:BOT_OUT;
    }
    return true;
}
bool disk_out(UsbDisk *d,const u8 *p,unsigned n) {
    if(!p || d->phase==BOT_OFF || d->halt&HALT_OUT) return false;
    if(d->phase==BOT_COMMAND) return command(d,p,n);
    if(d->phase!=BOT_OUT || n!=d->packet || n>d->left) return reset_required(d);
    bytes(d->block+(d->done&511),p,n);
    d->done+=n;
    d->left-=n;
    if(!(d->done&511)) {
        if(!present(d) || !storage_write(d->card,d->sector++,d->block,1)) {
            fail(d,3,0x0c,2);
            finish(d,HALT_OUT);
            return true;
        }
        d->residue-=512;
    }
    if(!d->left) {
        synchronize(d); /* Every successful WRITE includes the card's ready check. */
        finish(d,HALT_OUT);
    }
    return true;
}
unsigned disk_in(UsbDisk *d,u8 *p,unsigned capacity) {
    if(!p || d->halt&HALT_IN) return 0;
    if(d->phase==BOT_STATUS && capacity>=13) {
        store32(p,0x53425355);store32(p+4,d->tag);store32(p+8,d->residue);p[12]=d->status;
        if(!d->status && d->clear_sense) d->key=d->asc=d->ascq=0;
        if(d->status==2) reset_required(d);
        else d->phase=BOT_COMMAND;
        return 13;
    }
    if(d->phase!=BOT_IN) return 0;
    unsigned n=d->left>d->packet?d->packet:d->left;
    if(capacity<n) return 0;
    if(d->reading && !(d->done&511) && (!present(d) || !storage_read(d->card,d->sector++,d->block,1))) {
        fail(d,3,0x11,0);
        finish(d,HALT_IN);
        return 0;
    }
    bytes(p,d->block+(d->done&511),n);
    d->residue-=n;
    d->done+=n;
    d->left-=n;
    if(!d->left) finish(d,HALT_IN);
    return n;
}
