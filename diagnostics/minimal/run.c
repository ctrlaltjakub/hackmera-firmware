/* Smallest in-memory update exercise using the regular signature, selection,
 * two-pass copy and trial code. Only storage here is caller-owned scratch RAM.
 * Trial releases can never confirm themselves as a production camera. */
#include "minimal.h"
#ifdef MINI_EARLY_TEST
#include "early.h"
#endif

static u8 *region(Mini *m,unsigned bank,u32 offset,unsigned n) {
    if(bank>1 || !n || n>MINI_CODE) return NULL;
    if(offset<=1024 && n<=1024-offset) return m->store->bytes[bank]+offset;
    if(offset<FW_CODE || offset-FW_CODE>MINI_CODE-n) return NULL;
    return m->store->bytes[bank]+1024+(offset-FW_CODE);
}
static bool read_bank(void *user,unsigned bank,u32 pos,void *dst,u32 n) {
    u8 *p=region(user,bank,pos,n);
    if(!p) return false;
    bytes(dst,p,n);
    return true;
}
static bool erase(void *user,unsigned bank) {
    Mini *m=user;
    if(bank!=1) return false;
    for(unsigned i=0;i<MINI_BANK;i++) m->store->bytes[1][i]=255;
    return true;
}
static bool write_page(void *user,unsigned bank,u32 pos,const void *src,u32 n) {
    u8 *p=region(user,bank,pos,n);
    if(!p || bank!=1 || pos%256 || n>256) return false;
    for(unsigned i=0;i<n;i++) if(p[i]!=255) return false;
    bytes(p,src,n);
    return true;
}
static bool scratch(void *user) { return ((Mini *)user)->store!=NULL; }
static bool accept(void *user,const Release *from,const Release *to) {
    (void)user;
    return from->build==1 && to->build==2 && from->bytes==MINI_CODE && to->bytes==MINI_CODE;
}
static bool trusted(const u8 *image,unsigned build) {
    if(build!=1 && build!=2) return false;
    unsigned n=build==1?MINI_A_BYTES:MINI_B_BYTES;
    if(!same(image,(const void *)(build==1?hma:hmb),n)) return false;
    for(unsigned i=n;i<MINI_CODE;i++) if(image[i]) return false;
    return true;
}
bool mini_init(Mini *m) {
    u8 *p=m->store->bytes[0];
    const u8 *first=m->examples->first;
    if(read32(first+8)!=1 || read32(first+12)!=MINI_CODE) return false;
    for(unsigned i=0;i<MINI_BANK;i++) p[i]=255;
    bytes(p,first,FW_HEADER);
    for(unsigned i=1;i<=3;i++) {
        u8 *tag=p+i*256;
        bytes(tag,i==1?"HMPR":i==2?"HMTR":"HMOK",4);
        store32(tag+4,1);
        bytes(tag+8,first+128,64);
    }
    clear(p+1024,MINI_CODE);
    bytes(p+1024,(const void *)hma,MINI_A_BYTES);
    return erase(m,1);
}
Update mini_run(Mini *m,bool request) {
    if(m->count>m->limit || m->limit-m->count<(request?6u:4u)) return FW_STORAGE;
    bool ready=gp_entry_expected(m->clock,m->watchdog);
    if(!mini_note(m,ENTER,ready?FW_OK:FW_UNKNOWN,NULL,0)) return FW_STORAGE;
    if(!ready) return FW_UNKNOWN;
    Loader loader={
        .banks={m,read_bank,erase,write_page,scratch},
        .trust={{0xface,0x140a,0x9109,2048},m->examples->key,true},
        .accept=accept
    };
    Choice choice;
    if(!mini_note(m,LOAD,PROGRESS,NULL,0)) return FW_STORAGE;
    Update result=boot_load_best(&loader,true,&choice,m->output,MINI_CODE);
    if(result==FW_OK && (choice.release.bytes!=MINI_CODE ||
       !trusted(m->output,choice.release.build))) result=FW_INCOMPATIBLE;
    if(!mini_note(m,SELECTED,result,result==FW_OK?&choice:NULL,0)) result=FW_STORAGE;
    if(result!=FW_OK) {
        clear(m->output,MINI_CODE);
        return result;
    }
#ifdef MINI_RESET_TEST
    /* The fixed entry can run only the two exact, signed test routines. */
    extern u32 __app_start(u32,u32);
    u32 expected=m->clock;
#ifdef MINI_EARLY_TEST
    /* Keep the pre-setup sample in the report. Self-test the post-setup
     * value independently, never use a new reading as its own target. */
    expected=early_running_clock(expected);
#endif
    u32 returned=__app_start(expected,m->watchdog);
#else
    /* Single-session adapter uses built-in copies of those same routines. */
    u32 returned=choice.release.build==1?hma(m->clock,m->watchdog):hmb(m->clock,m->watchdog);
#endif
    result=returned==choice.release.build?FW_OK:FW_TEST_FAILED;
    if(!mini_note(m,RETURNED,result,&choice,returned)) return FW_STORAGE;
    if(!request || result!=FW_OK) return result;
    if(!mini_note(m,UPDATING,PROGRESS,&choice,0)) return FW_STORAGE;
    if(m->media) {
        if(!m->media->package(m->work)) result=FW_STORAGE;
        else if(!trusted(m->work+FW_HEADER,2)) result=FW_INCOMPATIBLE;
    } else {
        bytes(m->work,m->examples->second,FW_HEADER);
        clear(m->work+FW_HEADER,MINI_CODE);
        bytes(m->work+FW_HEADER,(const void *)hmb,MINI_B_BYTES);
    }
    if(result==FW_OK) {
        result=boot_stage(&loader,&choice,m->work,FW_HEADER+MINI_CODE);
    }
    if(!mini_note(m,STAGED,result,&choice,0)) return FW_STORAGE;
    return result;
}
