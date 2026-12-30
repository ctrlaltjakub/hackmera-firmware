/* Polled software side of the control endpoint. The board remains
 * responsible for reset detection, speed negotiation and address latching. */
#include "gp_ep0.h"

enum {
    MASK=0x340/4, SETUP_DATA=0x348/4, CTRL=0x34c/4, COUNT=0x350/4,
    FIFO=0x354/4, HALT=0x3bc/4, PENDING=0x400/4, ENABLE=0x404/4,
    TX=1, IN_READY=8, OUT_RELEASE=32, ACTIVE=256,
    IRQ_IN=16, IRQ_OUT=8, PACKET=64, TIMEOUT=1000
};
static volatile u32 *const usb=(volatile u32 *)(uintptr_t)0xd1100000;

static unsigned group(unsigned n) { return n<4?n:4; }
static void arm(unsigned done) {
    usb[PENDING]=done;
    usb[ENABLE]|=done;
    usb[CTRL]|=ACTIVE | (done==IRQ_IN?IN_READY:0);
}
static void transmit(const u8 *src,unsigned n) {
    usb[CTRL]|=TX;
    usb[COUNT]=0;
    for(unsigned i=0;i<n;i+=4) {
        unsigned length=group(n-i);
        u32 word=0;
        for(unsigned j=0;j<length;j++) word|=(u32)src[i+j]<<(8*j);
        usb[MASK]=(1u<<length)-1;
        usb[FIFO]=word;
    }
    if(n) usb[COUNT]=n;
    arm(IRQ_IN);
}
static void listen(void) {
    usb[CTRL]|=OUT_RELEASE;
    usb[CTRL]&=~TX;
    arm(IRQ_OUT);
}
static void receive(u8 *dst,unsigned n) {
    for(unsigned i=0;i<n;i+=4) {
        unsigned length=group(n-i);
        usb[MASK]=(1u<<length)-1;
        u32 word=usb[FIFO];
        for(unsigned j=0;j<length;j++) dst[i+j]=word>>(8*j);
    }
    usb[CTRL]|=OUT_RELEASE;
}
static void fresh(GpControl *p) {
    p->stage=EP_IDLE;
    p->offset=p->size=0;
    p->address=-1;
    p->short_end=false;
}
bool gp_ep0_begin(GpControl *p,Usb *u,bool owned) {
    if(!p) return false;
    p->device=NULL;
    fresh(p);
    if(!owned || !u || !u->camera || !u->camera->attached) return false;
    p->device=u;
    return true;
}
void gp_ep0_end(GpControl *p) {
    if(p) clear(p,sizeof *p);
}
static GpResult stall(GpControl *p) {
    fresh(p);
    p->stage=EP_REJECT;
    usb[HALT]|=1;
    return EP_STALL;
}
static void send_next(GpControl *p) {
    unsigned n=p->size-p->offset;
    if(n>PACKET) n=PACKET;
    if(!n) p->short_end=false;
    transmit(p->data+p->offset,n);
    p->offset+=n;
}
static GpResult dispatch(GpControl *p,GpSetup handle,void *ctx) {
    bool in=(p->request[0]&128)!=0;
    unsigned requested=read16(p->request+6);
    int result=handle(ctx,p,in?0:requested);
    if(result<0 || (unsigned)result>sizeof p->data || (unsigned)result>requested ||
       (!in && result)) return stall(p);
    if(in && requested) {
        p->offset=0;
        p->size=(unsigned)result;
        p->short_end=p->size<requested && !(p->size%PACKET);
        p->stage=EP_READ;
        send_next(p);
    } else {
        p->stage=EP_WRITE_STATUS;
        transmit(NULL,0);
    }
    return EP_PENDING;
}
static GpResult setup(GpControl *p,GpSetup handle,void *ctx) {
    /* New SETUP abandons a prior transfer and supersedes any pending
     * address. The controller must discard the previous packet on SETUP. */
    fresh(p);
    store32(p->request,usb[SETUP_DATA]);
    store32(p->request+4,usb[SETUP_DATA]);
    unsigned length=read16(p->request+6);
    if((p->request[0]&128) || !length) return dispatch(p,handle,ctx);
    if(length>sizeof p->data) return stall(p);
    p->stage=EP_WRITE;
    p->size=length;
    listen();
    return EP_PENDING;
}
GpResult gp_ep0_step(GpControl *p,GpEvent event,u32 ms,GpSetup handle,void *ctx) {
    if(!p || !handle) return EP_IGNORED;
    if(event==EP_RESET) {
        fresh(p);
        return EP_COMPLETE;
    }
    if(event==EP_SETUP) {
        p->since=ms;
        return setup(p,handle,ctx);
    }
    if(p->stage==EP_IDLE || p->stage==EP_REJECT) return EP_IGNORED;
    if(ms-p->since>=TIMEOUT) {
        usb[CTRL]&=~ACTIVE;
        return stall(p);
    }
    if(event!=EP_SENT && event!=EP_RECEIVED) return EP_IGNORED;
    p->since=ms;
    usb[CTRL]&=~ACTIVE;
    if(event==EP_SENT) {
        if(p->stage==EP_WRITE_STATUS) {
            int address=p->address;
            fresh(p);
            if(address<0) return EP_COMPLETE;
            p->address=address;
            return EP_ADDRESS;
        }
        if(p->stage!=EP_READ) return stall(p);
        if(p->offset<p->size || p->short_end) send_next(p);
        else {
            p->stage=EP_READ_STATUS;
            listen();
        }
        return EP_PENDING;
    }
    unsigned n=usb[COUNT];
    if(p->stage==EP_READ_STATUS && !n) {
        fresh(p);
        return EP_COMPLETE;
    }
    if(p->stage!=EP_WRITE || n>PACKET || n>p->size-p->offset ||
       (n<PACKET && n!=p->size-p->offset)) return stall(p);
    receive(p->data+p->offset,n);
    p->offset+=n;
    if(p->offset==p->size) return dispatch(p,handle,ctx);
    listen();
    return EP_PENDING;
}

static int camera_setup(void *ctx,GpControl *p,unsigned n) {
    Usb *u=ctx;
    u8 address=u->address;
    int result=usb_control(u,p->request,(p->request[0]&128)?NULL:p->data,n,
                           p->data,sizeof p->data);
    if(result>=0 && !p->request[0] && p->request[1]==5) {
        p->address=u->address;
        u->address=address;
    }
    return result;
}

GpResult gp_ep0_event(GpControl *p,GpEvent event,u32 ms) {
    if(!p || !p->device || !p->device->camera || !p->device->camera->attached)
        return EP_IGNORED;
    if(event==EP_RESET) usb_reset(p->device,p->device->fast);
    GpResult result=gp_ep0_step(p,event,ms,camera_setup,p->device);
    if(result==EP_ADDRESS) {
        p->device->address=(u8)p->address;
        p->address=-1;
    }
    return result;
}
