/* Control-only USB laboratory session for the minimal ARM program.
 * The board model supplies powered, routed hardware, a dedicated USB
 * identity, connection and address latching. Never attach
 * this to the legacy USB stack, mounted storage or a shipping camera. */
#include "restart.h"
#include "gp_ep0.h"
#include "gp_initial.h"
#include "gp_tick.h"
#include "gp_watchdog.h"
#ifdef MINI_EARLY_TEST
#include "attach.h"
#endif

enum {
    BUS_RESET=1, SETUP=4, IRQ_OUT=8, IRQ_IN=16, EVENTS=29,
    CTRL=0x34c/4, PENDING=0x400/4, ENABLE=0x404/4,
    REPORT=0x6a, RESTART=0x6b, TAG=0x484d, VERSION=1,
    MAX_ROUNDS=6, WINDOW_US=30000000, INTERVAL_US=100000
};
static volatile u32 *const usb=(volatile u32 *)0xd1100000;
static volatile const u32 *const power=(volatile const u32 *)0xd0000068;

/* The file on disk has no USB identity or enabled session. The harness
 * fills this in when it supplies the synthetic board. The descriptor and
 * the three live link fields survive a software branch back to reset.
 * All request state and program scratch live in BSS and are cleared. */
struct {
    u32 tag;
    u16 vendor,product;
    u8 session[8],ticket[16];
    u32 round,address,configured;
} lab_link={.tag=0xffffffffu};
static GpControl pipe;
typedef struct {
    const Mini *run;
    unsigned next,result;
    bool safe;
    enum { NORMAL, BUFFERED_SETUP, REPORT_ONLY } inbox;
#ifdef MINI_EARLY_TEST
    bool initializing,failed,await_reset;
#endif
    enum { NONE, CONFIGURE, REBOOT } action;
    u8 configuration;
} Session;

static bool connected(void) {
    return (*power&4)!=0;
}
static bool healthy(void) {
    uint64_t sample=gp_entry_sample();
    return connected() && gp_entry_expected(sample,sample>>32) &&
           *(volatile const u32 *)0xc0020060==0xa061;
}
static unsigned descriptor(u8 *out,unsigned type,unsigned limit) {
    u8 device[]={18,1,0x10,1,0,0,0,64,0,0,0,0,0,1,0,1,0,1};
    /* One vendor-specific interface, no disk and no non-control pipes. */
    static const u8 config[]={9,2,18,0,1,1,0,0xc0,50, 9,4,0,0,0,255,0,0,0};
    static const u8 language[]={4,3,9,4};
    static const char name[]="Hackmera startup lab";
    store16(device+8,lab_link.vendor);
    store16(device+10,lab_link.product);
    unsigned n;
    if(type==0x100) { n=sizeof device; bytes(out,device,n); }
    else if(type==0x200) { n=sizeof config; bytes(out,config,n); }
    else if(type==0x300) { n=sizeof language; bytes(out,language,n); }
    else {
        n=sizeof name*2;
        out[0]=n; out[1]=3;
        for(unsigned i=0;i<sizeof name-1;i++) store16(out+2+2*i,name[i]);
    }
    return n<limit?n:limit;
}
static int dispatch(void *ctx,GpControl *p,unsigned n) {
    Session *s=ctx;
    const u8 *q=p->request;
    u8 *d=p->data;
    unsigned kind=q[0],op=q[1],v=read16(q+2),index=read16(q+4),length=read16(q+6);
    bool report=kind==0xc0 && op==REPORT && index==TAG && v==VERSION && length==256;
    if(s->inbox==REPORT_ONLY && !report) return -1;
    if(kind==0x80 && op==6 && length &&
       ((!index && (v==0x100 || v==0x200 || v==0x300)) || (index==0x409 && v==0x301)))
        return descriptor(d,v,length);
    if(!kind && op==5 && !index && !length && v<=127 && !lab_link.configured) {
        p->address=v;
        return 0;
    }
    if(!kind && op==9 && !index && !length && v<=1 && lab_link.address) {
        s->action=CONFIGURE;
        s->configuration=v;
        return 0;
    }
    if(kind==0x80 && op==8 && !v && !index && length==1 && lab_link.address) {
        d[0]=lab_link.configured;
        return 1;
    }
    if(!op && !v && !index && length==2 &&
       (kind==0x80 || (kind==0x81 && lab_link.configured) || kind==0x82)) {
        store16(d,kind==0x80?1:0);
        return 2;
    }
    if(!lab_link.configured) return -1;
    if(kind==0x81 && op==10 && !v && !index && length==1) { d[0]=0; return 1; }
    if(kind==1 && op==11 && !v && !index && !length) return 0;
    if(index!=TAG || v!=VERSION) return -1;
    if(report) {
        const Mini *m=s->run;
        if(!m->count || m->count>6) return -1;
        bytes(d,"HMS1",4);
        bytes(d+4,lab_link.session,8);
        store32(d+12,lab_link.round);
        store32(d+16,s->next);
        d[20]=m->count; d[21]=s->result; d[22]=s->safe; d[23]=0;
        unsigned total=24+m->count*MINI_RECORD;
        for(unsigned i=24;i<total;i++) d[i]=m->report[i-24];
        store32(d+total,fingerprint(d,total));
        return total+4;
    }
    if(kind!=0x40 || op!=RESTART || length!=40 || n!=40 || !s->safe ||
       !same(d,"HMRB",4) || !same(d+4,lab_link.session,8) ||
       read32(d+12)!=lab_link.round || read32(d+16)!=s->next ||
       !same(d+20,lab_link.ticket,16) || fingerprint(d,36)!=read32(d+36) ||
       !healthy()) return -1;
    /* Receiving a complete payload is not a completed USB transaction. */
    s->action=REBOOT;
    return 0;
}

static GpEvent event(Session *s) {
    u32 flags=usb[PENDING]&usb[ENABLE]&EVENTS;
    if(!flags) return EP_TIMER;
    /* Bus resets and fresh SETUP always supersede a previous completion. */
    if(flags&BUS_RESET) {
        usb[PENDING]=flags;
#ifdef MINI_EARLY_TEST
        if(s->initializing) {
            if(!test_bus_reset()) s->failed=true;
            else s->await_reset=false;
        }
#else
        (void)s;
#endif
        return EP_RESET;
    }
    if(flags&SETUP) {
        usb[PENDING]=flags;
        return (usb[CTRL]&6)?EP_SETUP:EP_RESET;
    }
    usb[ENABLE]&=~flags;
    usb[PENDING]=flags;
    if(flags==IRQ_OUT && (usb[CTRL]&64)) return EP_RECEIVED;
    if(flags==IRQ_IN && !(usb[CTRL]&16)) return EP_SENT;
    return EP_RESET;
}
static bool nonzero(const u8 *p,unsigned n) {
    u8 bits=0;
    while(n--) bits|=*p++;
    return bits!=0;
}
__attribute__((noinline)) static bool poll_link(Session *s,u32 ms) {
    GpEvent e=event(s);
#ifdef MINI_EARLY_TEST
    if(s->failed || (s->await_reset && e!=EP_TIMER)) {
        s->failed=true;
        return false;
    }
#endif
    if(e==EP_SETUP || e==EP_RESET) {
        s->action=NONE;
        /* Keep the restriction through an OUT payload, even though its
         * dispatch occurs on a later poll. A new setup supersedes it. */
        s->inbox=(e==EP_SETUP && s->inbox==BUFFERED_SETUP)?REPORT_ONLY:NORMAL;
    }
    if(e==EP_RESET) lab_link.address=lab_link.configured=0;
    GpResult status=gp_ep0_step(&pipe,e,ms,dispatch,s);
    if(status==EP_STALL) s->action=NONE;
    if(status==EP_ADDRESS) lab_link.address=pipe.address;
    if(status!=EP_COMPLETE || e!=EP_SENT) return false;
    bool reboot=s->action==REBOOT;
    if(s->action==CONFIGURE) lab_link.configured=s->configuration;
    s->action=NONE;
    return reboot;
}
#ifdef MINI_CHAIN_TEST
/* The small loader runs on battery. Only a successful first boot with
 * closed storage may wait for insertion. A reconnect cannot extend the
 * time limit of a previous session or resume a disconnected restart. */
static bool cable_arrived(u32 (*now)(void *)) {
    u32 start=now(NULL),last=start,served=start,flat=0;
    for(;;) {
        u32 value=*power,t=now(NULL);
        flat=t==last?flat+1:0;
        if(t-start>=10000000 || flat>4096 || t-last>INTERVAL_US) return false;
        if(value==0x24) return true;
        if((value&~1u)!=0x20 || *(volatile const u32 *)0xc0020060!=0xa061) return false;
        if(t-served>=INTERVAL_US) {
            if(!gp_watchdog_checkpoint()) return false;
            served=t;
        }
        last=t;
    }
}
#endif
bool mini_link(const Mini *m,unsigned result,unsigned next,bool safe,u32 (*now)(void *)) {
    bool known=lab_link.tag==0x31555348;
#ifdef MINI_EARLY_TEST
    bool initialize=lab_link.tag==0x32555348;
    known=known || initialize;
#endif
#ifdef MINI_CHAIN_TEST
    if(!initialize || !safe || result!=FW_OK ||
       (!lab_link.round && !cable_arrived(now))) return false;
#endif
    if(!known || !lab_link.vendor || !lab_link.product ||
       !nonzero(lab_link.ticket,16) || !nonzero(lab_link.session,8) ||
       !healthy() || lab_link.round>MAX_ROUNDS) return false;
    Session s={.run=m,.result=result,.next=next,
               .safe=safe && result==FW_OK && lab_link.round<MAX_ROUNDS};
#ifdef MINI_EARLY_TEST
    if(initialize) {
        if(!safe || result!=FW_OK || !test_attach(lab_link.round!=0)) return false;
        s.initializing=true;
        s.await_reset=!lab_link.round;
    }
#endif
    /* A status poll may already be waiting after our own restart.
     * Preserve it and bus resets. Never carry a command, data completion
     * or a request from a previous controller owner into this session. */
    usb[ENABLE]&=~EVENTS;
    if(lab_link.round) {
        u32 pending=usb[PENDING];
        if(pending&(IRQ_IN|IRQ_OUT)) return false;
        if(pending&SETUP) s.inbox=BUFFERED_SETUP;
    } else usb[PENDING]=EVENTS;
    usb[ENABLE]|=SETUP|BUS_RESET;
    u32 start=now(NULL),last=start,served=start,flat=0;
    for(;;) {
        u32 tick=now(NULL);
        flat=last==tick?flat+1:0;
        if(!connected() || flat>4096 || tick-last>INTERVAL_US || tick-start>=WINDOW_US) break;
        last=tick;
        if(poll_link(&s,(tick-start)/1000)) {
            /* The transfer can begin inside the allowed window and its
             * acknowledgement arrive outside it. Check again at commit. */
            u32 finish=now(NULL);
            if(finish-start>=WINDOW_US || finish-tick>INTERVAL_US ||
               !s.safe || !healthy() || (usb[PENDING]&(BUS_RESET|SETUP))) break;
            usb[ENABLE]&=~EVENTS;
            if(!gp_watchdog_checkpoint() || !gp_fine_end()) return false;
            lab_link.round++;
            return true;
        }
#ifdef MINI_EARLY_TEST
        if(s.failed) break;
#endif
        /* Only a closed, clean card and completed foreground polling
         * intervals count. No USB event can extend the overall window.
         * A stuck timer, outstanding storage or a changed mode earns no
         * service. This does not assume a particular hardware timeout. */
        if(s.safe && tick-served>=INTERVAL_US) {
            if(!healthy() || !gp_watchdog_checkpoint()) break;
            served=tick;
        }
    }
    usb[ENABLE]&=~EVENTS;
    return false;
}
