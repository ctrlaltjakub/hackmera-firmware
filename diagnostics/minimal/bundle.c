/* Model only. A laboratory assignment in the first stage identifies one
 * owner-controlled test key. The diagnostic has no internal write interface.
 * The assigned signer must trust every instruction of its own test build.
 * A signature does not sandbox a program on this processor. */
#include "bundle.h"
#include "gp_watchdog.h"

#ifdef MINI_CHAIN_TEST
#include "binding.h"
/* A separate test profile and key. End the RAM copy before the
 * claim, with the reserved final sector also outside the code. */
enum { MAX_BYTES=(CLAIM_AT-1)*512, BODY=0x130000, BOARD=0xfac1 };
#else
enum { BOARD=0xface, MAX_BYTES=28672, BODY=0x130000, LOG=MAX_BYTES+18688,
       NOTES=14, RECORDS=NOTES*MINI_RECORD, RESULT=LOG+RECORDS };
#endif
extern u8 card_memory[] __attribute__((visibility("hidden")));
extern u8 package_start[] __attribute__((visibility("hidden")));
extern u32 invoke_candidate(void);
extern const u8 assigned_key[32] __attribute__((visibility("hidden")));

static bool assigned(void) {
    bool repeated=true,placeholder=assigned_key[0]==255;
    for(unsigned i=1;i<32;i++) {
        if(assigned_key[i]!=assigned_key[0]) repeated=false;
        if(assigned_key[i]) placeholder=false;
    }
    return !repeated && !placeholder;
}

bool bundle_location(Bundle *job,u32 start,const u32 id[4]) {
    if(!(id[0]|id[1]|id[2]|id[3]) ||
       (id[0]&id[1]&id[2]&id[3])==0xffffffffu) return false;
    if(job->phase==FETCH) {
        job->start=start;
        bytes(job->card,id,16);
    }
    return job->start==start && same(job->card,id,16);
}

bool bundle_header(Bundle *job,const u8 *data) {
    for(unsigned i=0;i<256;i++) if(data[i]) return false;
    const u8 *p=data+256;
    if(job->phase==FETCH) {
        u32 n=read32(p+12);
        if(n<4096 || n>MAX_BYTES || n%512 || !same(p,"HMX1",4) ||
           read32(p+4)!=1 || !read32(p+8)) return false;
#ifdef MINI_CHAIN_TEST
        if(n!=MAX_BYTES) return false;
#endif
        job->size=n;
        bytes(job->header,p,FW_HEADER);
        bytes(job->code-FW_HEADER,p,FW_HEADER);
    }
    return same(job->header,p,FW_HEADER);
}

static void seal(u8 *p) {
    store32(p+508,fingerprint(p,508));
}
static void marker(const Bundle *job,unsigned index,bool claimed,u8 *frame) {
    clear(frame,512);
    bytes(frame,claimed?"HMT1":"HMT0",4);
    store32(frame+4,index);
    bytes(frame+8,job->header,FW_HEADER);
    bytes(frame+264,assigned_key,32);
    if(claimed) store32(frame+296,job->start);
#ifdef MINI_CHAIN_TEST
    if(claimed) store32(frame+300,job->second);
#endif
    seal(frame);
}
bool bundle_expected(Bundle *job,unsigned index,const u8 *data) {
    if(index!=CLAIM_AT && index!=RESULT_AT) return false;
    marker(job,index,index==CLAIM_AT && job->phase==FINISH,job->frame);
    return same(job->frame,data,512);
}
bool bundle_output(Bundle *job,u8 *frame) {
    if(job->phase==CLAIM) {
        marker(job,CLAIM_AT,true,frame);
        return true;
    }
#ifdef MINI_CHAIN_TEST
    return false;
#else
    if(job->phase!=FINISH) return false;
    clear(frame,512);
    bytes(frame,"HMT2",4);
    bytes(frame+4,job->header+8,4);
    bytes(frame+8,job->header+128,32);
    bytes(frame+40,job->code+RESULT,12);
    store32(frame+52,job->start);
    store32(frame+56,NOTES);
    bytes(frame+60,job->code+LOG,RECORDS);
    seal(frame);
    return true;
#endif
}

/* The model uses a unique test key and fictitious hardware number. Verify
 * the complete body once before claiming the file and again before entry. */
static bool authenticated(const Bundle *job) {
    Release release;
    Trust trust={{BOARD,0x140a,0x9109,2048},assigned_key,true};
    const u8 *p=job->code-FW_HEADER;
    return gp_watchdog_checkpoint() && same(p,job->header,FW_HEADER) &&
           release_check(trust,p,FW_HEADER+job->size,&release)==FW_OK &&
           release.bytes==job->size && gp_watchdog_checkpoint();
}
static bool transfer(Bundle *job,u8 *out) {
    if(bundle_access(job,out)) return true;
    out[0]='C'+job->phase;
    return false;
}
u32 return_boot(u32 clock,u32 mode) {
    u8 *out=card_memory;
    u8 *candidate=package_start+FW_HEADER;
    Bundle job={.phase=FETCH,.code=candidate};
    clear(out,12);
    out[0]='B';
    if(clock!=0x8c1d || mode!=0x8005 || (uintptr_t)candidate!=BODY || !assigned()) return 0;
    if(!transfer(&job,out)) return 0;
    out[0]='V';
    if(!authenticated(&job)) return 0;
    job.phase=CLAIM;
    if(!transfer(&job,out)) return 0;
    out[0]='W';
    if(!authenticated(&job)) return 0;
#ifdef MINI_CHAIN_TEST
    /* No call back into the loader. Do not copy a vector into low RAM.
     * The stage owns its own stacks, card and log once it starts. */
    Binding *binding=(Binding *)BINDING_ADDR;
    binding->tag=BINDING_ID;
    bytes(binding->card,job.card,sizeof job.card);
    binding->serial=job.volume;
    binding->log=job.log;
    binding->check=fingerprint((const u8 *)binding,offsetof(Binding,check));
    if(!gp_watchdog_checkpoint()) return 0;
    invoke_candidate();
    return 0;
#else
    /* Only the new trial may provide these records. A previous report
     * left in RAM must never count as a successful return. */
    clear(candidate+LOG,RECORDS+12);
    if(!gp_watchdog_checkpoint()) return 0;
    u32 answer=invoke_candidate();
    const u8 *summary=candidate+RESULT;
    out[0]='X';
    if(!gp_watchdog_checkpoint() || answer!=read32(summary) ||
       summary[0]!='H' || summary[1]!=3 || summary[2]!=NOTES || summary[3] ||
       read32(summary+4)!=fingerprint(candidate+LOG,RECORDS) ||
       read32(summary+8)!=fingerprint(summary,8)) return 0;
    job.phase=FINISH;
    if(!transfer(&job,out)) return 0;
    bytes(out,summary,12);
    out[0]='T';
    store32(out+8,fingerprint(out,8)^fingerprint(job.header,FW_HEADER));
    return read32(out);
#endif
}
