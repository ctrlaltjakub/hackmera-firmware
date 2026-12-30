#include "boot.h"
#include "monocypher-ed25519.h"

/* In each bank, three independent flash pages follow the signed header.
 * Each is programmed at most once per erase. A torn page is unusable.
 * The old confirmed bank is never touched when staging or trying its peer. */
enum { READY=256, ATTEMPT=512, HEALTHY=768, PAGE=256, STAMP=72 };
typedef enum { ERASED, VALID, TORN } Mark;
typedef enum { UNUSABLE, CANDIDATE, TRIED, GOOD } State;
typedef struct { Release release; State state; } Bank;
static bool power(Banks b) { return b.power_ok && b.power_ok(b.user); }
static bool read_at(Banks b,unsigned index,unsigned pos,void *dst,unsigned n) {
    return index<2 && pos<FW_BANK_BYTES && n<=FW_BANK_BYTES-pos &&
        b.read && b.read(b.user,index,pos,dst,n);
}
static bool program(Banks b,unsigned bank,u32 offset,const u8 *data,u32 n) {
    u8 copy[PAGE];
    return n && n<=PAGE && !(offset%PAGE) && offset<=FW_BANK_BYTES-PAGE &&
        bank<2 && power(b) && b.page && b.page(b.user,bank,offset,data,n) &&
        read_at(b,bank,offset,copy,n) && same(copy,data,n);
}
static void stamp(u8 p[STAMP],u32 type,const Release *r) {
    bytes(p,type==READY?"HMPR":type==ATTEMPT?"HMTR":"HMOK",4);
    store32(p+4,r->build);
    bytes(p+8,r->hash,64);
}
static Mark mark(Banks b,unsigned bank,u32 type,const Release *r) {
    u8 got[STAMP],expected[STAMP];
    if(!read_at(b,bank,type,got,sizeof got)) return TORN;
    stamp(expected,type,r);
    if(same(got,expected,sizeof got)) return VALID;
    for(unsigned i=0;i<sizeof got;i++) if(got[i]!=255) return TORN;
    return ERASED;
}
static bool record(Banks b,unsigned bank,u32 type,const Release *r) {
    u8 page[STAMP];
    stamp(page,type,r);
    return mark(b,bank,type,r)==ERASED && program(b,bank,type,page,sizeof page);
}
static bool image(Loader *l,unsigned bank,Release *r,u8 *ram,unsigned usable) {
    u8 header[FW_HEADER],block[1024],digest[64];
    if(!read_at(l->banks,bank,0,header,sizeof header) ||
       release_header(l->trust,header,FW_HEADER+read32(header+12),r)!=FW_OK ||
       (ram && usable<r->bytes)) return false;
    crypto_sha512_ctx ctx;
    crypto_sha512_init(&ctx);
    for(unsigned pos=0;pos<r->bytes;) {
        unsigned n=r->bytes-pos;
        if(n>sizeof block) n=sizeof block;
        u8 *dst=ram?ram+pos:block;
        if(!read_at(l->banks,bank,FW_CODE+pos,dst,n)) return false;
        crypto_sha512_update(&ctx,dst,n);
        pos+=n;
    }
    crypto_sha512_final(&ctx,digest);
    return same(digest,r->hash,64);
}
static Bank inspect(Loader *l,unsigned index) {
    Bank slot={0};
    Banks b=l->banks;
    Release *r=&slot.release;
    if(!image(l,index,r,NULL,0) || mark(b,index,READY,r)!=VALID) return slot;
    Mark tried=mark(b,index,ATTEMPT,r);
    Mark healthy=mark(b,index,HEALTHY,r);
    if(tried==ERASED && healthy==ERASED) slot.state=CANDIDATE;
    if(tried==VALID && healthy==ERASED) slot.state=TRIED;
    if(tried==VALID && healthy==VALID) slot.state=GOOD;
    return slot;
}
static int fallback(const Bank bank[2]) {
    if(bank[0].state!=GOOD) return bank[1].state==GOOD?1:-1;
    if(bank[1].state!=GOOD) return 0;
    if(bank[1].release.build==bank[0].release.build &&
       !release_same(&bank[0].release,&bank[1].release)) return -1;
    return bank[1].release.build>bank[0].release.build?1:0;
}
Update boot_choose(Loader *l,bool allow_trial,Choice *choice) {
    if(!l || !choice || !l->trust.qualified) return FW_UNKNOWN;
    Bank slots[2]={inspect(l,0),inspect(l,1)};
    int old=fallback(slots);
    if(old<0) return FW_FALLBACK_MISSING;
    *choice=(Choice){old,false,slots[old].release};
    int next=1-old;
    if(allow_trial && slots[next].state==CANDIDATE &&
       slots[next].release.build>choice->release.build &&
       record(l->banks,next,ATTEMPT,&slots[next].release))
        *choice=(Choice){next,true,slots[next].release};
    return FW_OK;
}
Update boot_load(Loader *l,const Choice *choice,u8 *ram,unsigned usable) {
    if(!l || !choice || !ram || choice->bank>1) return FW_UNKNOWN;
    const Release *r=&choice->release;
    Release copy;
    unsigned b=choice->bank;
    if(!image(l,b,&copy,ram,usable) || !release_same(&copy,r) ||
       mark(l->banks,b,READY,r)!=VALID || mark(l->banks,b,ATTEMPT,r)!=VALID ||
       mark(l->banks,b,HEALTHY,r)!=(choice->trial?ERASED:VALID)) {
        clear(ram,usable>FW_MAX?FW_MAX:usable);
        return FW_HASH;
    }
    return FW_OK;
}
Update boot_load_best(Loader *l,bool allow_trial,Choice *choice,u8 *ram,unsigned usable) {
    if(!ram || !usable) return FW_UNKNOWN;
    Update result=boot_choose(l,allow_trial,choice);
    if(result!=FW_OK) return result;
    result=boot_load(l,choice,ram,usable);
    if(result==FW_OK) return FW_OK;
    /* The selected image can change on the way into RAM. That failed
     * copy has been wiped and has never run. One attempt only at the
     * other, confirmed image. Never try an unconfirmed peer as recovery. */
    unsigned other=1-choice->bank;
    Bank alternate=inspect(l,other);
    if(alternate.state!=GOOD || alternate.release.build>choice->release.build ||
       (alternate.release.build==choice->release.build &&
        !release_same(&alternate.release,&choice->release))) return result;
    Choice backup={other,false,alternate.release};
    if(boot_load(l,&backup,ram,usable)!=FW_OK) return result;
    *choice=backup;
    return FW_OK;
}

/* A short read and an invalid, fully read image are different. On startup
 * an unreadable peer can be ignored to keep a confirmed camera usable.
 * Before erasing either bank, require two agreeing reads of every part
 * that contributes to the decision. Retain the error even when inspect
 * would otherwise classify that bank as an interrupted older update. */
typedef struct { Banks device; bool failed; } Preflight;
static bool repeated(void *ctx,unsigned bank,u32 offset,void *dst,u32 count) {
    Preflight *check=ctx;
    u8 copy[PAGE],*bytes=dst;
    if(check->failed) return false;
    while(count) {
        u32 n=count>PAGE?PAGE:count;
        if(!read_at(check->device,bank,offset,bytes,n) ||
           !read_at(check->device,bank,offset,copy,n) || !same(bytes,copy,n)) {
            check->failed=true;
            return false;
        }
        offset+=n;bytes+=n;count-=n;
    }
    return true;
}
static bool before_erase(const Loader *l,Bank slots[2]) {
    Preflight check={l->banks,false};
    Loader reader={.trust=l->trust,.banks={.user=&check,.read=repeated}};
    slots[0]=inspect(&reader,0);
    slots[1]=inspect(&reader,1);
    return !check.failed;
}
Update boot_stage(Loader *l,const Choice *running,const u8 *package,unsigned size) {
    if(!l || !running || !l->trust.qualified || running->trial || running->bank>1)
        return FW_UNKNOWN;
    Banks b=l->banks;
    if(!power(b)) return FW_POWER;
    Release release;
    Update checked=release_check(l->trust,package,size,&release);
    if(checked!=FW_OK) return checked;
    Bank slots[2];
    if(!before_erase(l,slots)) return FW_STORAGE;
    int old=fallback(slots);
    if(old<0 || (unsigned)old!=running->bank ||
       !release_same(&slots[old].release,&running->release)) return FW_FALLBACK_MISSING;
    if(release.build<=running->release.build) return FW_NOT_NEWER;
    int next=1-old;
    if(slots[next].state==CANDIDATE) return FW_PENDING;
    if(!l->accept || !l->accept(l->context,&running->release,&release)) return FW_UNAPPROVED;
    if(!power(b) || !b.erase_bank || !b.page || !b.erase_bank(b.user,next)) return FW_STORAGE;
    for(u32 pos=0;pos<release.bytes;pos+=PAGE) {
        u32 n=release.bytes-pos;
        if(!program(b,next,FW_CODE+pos,package+FW_HEADER+pos,n<PAGE?n:PAGE)) return FW_STORAGE;
    }
    if(!program(b,next,0,package,FW_HEADER)) return FW_STORAGE;
    Release reread;
    if(!image(l,next,&reread,NULL,0) || !release_same(&reread,&release)) return FW_HASH;
    if(mark(b,next,ATTEMPT,&release)!=ERASED || mark(b,next,HEALTHY,&release)!=ERASED ||
       !record(b,next,READY,&release)) return FW_STORAGE;
    return FW_OK;
}
Update boot_confirm(Loader *l,const Choice *running,Startup checks) {
    if(!l || !running || !running->trial || running->bank>1 || !l->trust.qualified)
        return FW_UNKNOWN;
    if(!checks.first_frame || !checks.display || !checks.storage || !checks.keys ||
       !checks.usb || !checks.clock || !checks.watchdog) return FW_TEST_FAILED;
    if(!power(l->banks)) return FW_POWER;
    Bank proposed=inspect(l,running->bank),old=inspect(l,1-running->bank);
    if(proposed.state!=TRIED || old.state!=GOOD ||
       !release_same(&proposed.release,&running->release) ||
       old.release.build>=proposed.release.build) return FW_FALLBACK_MISSING;
    return record(l->banks,running->bank,HEALTHY,&running->release)?FW_OK:FW_STORAGE;
}
