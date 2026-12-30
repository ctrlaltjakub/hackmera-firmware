/* USB test session with no controller or storage access. The caller owns
 * the transport and serializes calls. Each cycle gets a new worker stack
 * and a new Mini. The two simulated banks persist for three cycles. */
#include "minimal.h"

enum { HELLO=0x70, START=0x71, STEP=0x72, NOTE=0x73, END=0x78,
       IDLE=0, RUNNING, DONE, FAILED, CYCLES=12, MAX_STEPS=4096,
       LIMIT=270000, BUDGET=48, REPLY=60, NOTES=6 };
typedef struct {
    u32 host_sp,worker_sp,budget;
    u32 opened,sequence,steps,total;
    bool enabled,busy;
    u8 state,cycle,result,count,expected;
    u8 ticket[8],tokens[CYCLES*2];
    _Alignas(4) u8 reply[REPLY];
} Session;
typedef struct {
    MiniStore bank;
    u8 work[FW_HEADER+MINI_CODE],output[MINI_CODE],log[NOTES*MINI_RECORD],guard[128];
} Trial;
_Static_assert(offsetof(Session,budget)==8 && sizeof(Session)<=1024,"Worker state");
_Static_assert(offsetof(Trial,output)==14592 && sizeof(Trial)<20480,"Worker memory");

extern Session warm_session __attribute__((visibility("hidden")));
extern Trial warm_trial __attribute__((visibility("hidden")));
extern const Examples fixture __attribute__((visibility("hidden")));
extern void warm_step(Session *);

/* This function, the dispatcher and the transport must be built without
 * -pg. Only the worker's own callees may yield back to the dispatcher. */
void warm_launch(Session *s) {
    Trial *t=&warm_trial;
    uint64_t hw=gp_entry_sample();
    bool first=s->cycle%3==0;
    Mini m={&t->bank,&fixture,t->work,t->output,t->log,hw,hw>>32,0,NOTES,true,NULL};
    if(m.clock!=0x8f1d || m.watchdog!=0x8005 || (first && !mini_init(&m))) {
        s->result=FW_UNKNOWN;
        return;
    }
    s->result=mini_run(&m,first);
    s->count=m.count;
    const u8 *returned=t->log+3*MINI_RECORD;
    if(s->result==FW_OK && (m.count!=(first?6u:4u) || returned[4]!=RETURNED ||
       read32(returned+20)!=s->expected)) s->result=FW_TEST_FAILED;
}

/* Private mix-up guards, distinct for every start. No code, addresses,
 * storage operations or reset of the camera can be supplied over USB. */
bool warm_open(const u8 ticket[32],u32 tick) {
    Session *s=&warm_session;
    clear(s,sizeof *s);
    if(!ticket || !read32(ticket)) return false;
    bytes(s->ticket,ticket,8);
    bytes(s->tokens,ticket+8,sizeof s->tokens);
    for(unsigned i=0;i<CYCLES;i++) {
        unsigned token=read16(s->tokens+2*i);
        if(!token) return false;
        for(unsigned j=0;j<i;j++) if(token==read16(s->tokens+2*j)) return false;
    }
    s->enabled=true;
    s->opened=tick;
    for(unsigned i=0;i<sizeof warm_trial.guard;i++) warm_trial.guard[i]=0x5a;
    return true;
}
static bool intact(const Session *s) {
    uintptr_t sp=s->worker_sp,base=(uintptr_t)s;
    if(sp && ((sp&3) || sp<base+21504 || sp>base+36864-56)) return false;
    for(unsigned i=0;i<sizeof warm_trial.guard;i++) if(warm_trial.guard[i]!=0x5a) return false;
    return true;
}
static void advance(Session *s) {
    s->busy=true;
    s->steps++;
    s->total++;
    s->budget=BUDGET;
    if(!intact(s)) {
        s->state=FAILED;
        s->result=FW_TEST_FAILED;
    } else {
        warm_step(s);
        if(!intact(s) || (s->worker_sp && s->steps==MAX_STEPS)) {
            s->state=FAILED;
            s->result=FW_TEST_FAILED;
        } else if(!s->worker_sp) {
            s->state=s->result?FAILED:DONE;
            s->cycle++;
        }
    }
    s->busy=false;
}
const u8 *warm_request(const u8 *q,u32 tick) {
    Session *s=&warm_session;
    if(!q || !s->enabled || s->busy) return NULL;
    if(tick-s->opened>=LIMIT || s->sequence>=60000) {
        s->enabled=false;
        return NULL;
    }
    unsigned op=q[1],arg=read16(q+2);
    if(q[0]!=0xc0 || read16(q+4)!=0x484d || read16(q+6)!=REPLY) return NULL;
    switch(op) {
        case START:
            if(s->state==RUNNING || s->state==FAILED || s->cycle>=CYCLES ||
               arg!=read16(s->tokens+2*s->cycle) || s->worker_sp) return NULL;
            s->state=RUNNING;
            s->result=PROGRESS;
            s->steps=s->count=0;
            s->expected=s->cycle%3==1?2:1;
            break;
        case STEP:
            if(arg!=s->cycle || s->state!=RUNNING || s->steps>=MAX_STEPS) return NULL;
            advance(s);
            break;
        case NOTE:
            if(s->state!=DONE || arg>=s->count || arg>=NOTES) return NULL;
            break;
        case HELLO:
            if(arg && arg!=0x1995) return NULL;
            break;
        case END:
            if(arg) return NULL;
            s->enabled=false;
            break;
        default: return NULL;
    }
    u8 *p=s->reply,*d=p+24;
    clear(p,REPLY);
    bytes(p,"HMLB",4);
    p[4]=1;
    p[5]=op;
    store16(p+6,arg);
    bytes(p+8,s->ticket,8);
    store32(p+16,++s->sequence);
    store32(p+20,tick);
    if(op==HELLO && arg==0x1995) {
        bytes(d,"Hackmera Lab",12);
        bytes(d+20,"RUN1",4);
    } else if(op==NOTE) {
        bytes(d,warm_trial.log+MINI_RECORD*arg,MINI_RECORD);
    } else {
        bytes(d,"RUN1",4);
        d[4]=s->state;
        d[5]=s->cycle;
        d[6]=s->result;
        d[7]=s->count;
        store32(d+8,s->steps);
        store32(d+12,s->total);
        store32(d+16,tick-s->opened);
        d[20]=s->expected;
    }
    store32(p+56,fingerprint(p,56));
    return p;
}
