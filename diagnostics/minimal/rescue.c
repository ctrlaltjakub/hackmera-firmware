/* Returning FAT32 experiments. The original rescue build is read-only.
 * The separate card trial has a single-use two-sector reporting path.
 * Neither build uses legacy routines, interrupts or internal chip access. */
#include "minimal.h"
#include "gp_sd.h"
#include "gp_watchdog.h"
#ifdef MINI_CARD_TRIAL
#include "bundle.h"
#endif

enum { CONTACTS=63, ROUTE=3u<<21, ENABLE=2048, BUSY=1|2|64|128,
       TICK=0x2061, FLAG=0x8000, TIMEOUT_US=26000,
       SESSION_US=2200000, WRITE_US=360000, READ_US=150000 };
static volatile u32 *const timer=(volatile u32 *)0xc0020060;
static volatile u32 *const sys=(volatile u32 *)0xd0000000;
static volatile u32 *const pins=(volatile u32 *)0xc0000040;
static volatile u32 *const route=(volatile u32 *)0xc0000108;
static volatile u32 *const sd=(volatile u32 *)0xc0250000;
typedef struct {
    GpSlot slot;
    SdResult (*send)(void *,SdCommand *);
    u32 start,us,fraction;
    u16 last,flat,commands;
    u8 cmd,phase;
#ifdef MINI_CARD_TRIAL
    Bundle *job;
    u32 permit;
    const u8 *frame;
#endif
} Reader;

static u32 elapsed(void *p) {
    Reader *r=p;
    u16 t=timer[4],delta=t-r->last;
    r->flat=delta?0:r->flat+1;
    r->last=t;
    u32 n=r->fraction+(u32)delta*16u;
    r->us+=n/9;
    r->fraction=n%9;
    return r->us;
}
static bool active(void *p) {
    Reader *r=p;
    u32 t=elapsed(r);
    u32 limit=TIMEOUT_US;
#ifdef MINI_CARD_TRIAL
    /* Allow the 32 GB test card its SDHC busy interval after data end.
     * Each timer sample still checks for a stall. No service or retry
     * is permitted just because the controller continues to be busy. */
    if(r->cmd==24) limit=WRITE_US;
    if(r->cmd==17) limit=READ_US;
#endif
    u32 visit=SESSION_US;
#ifdef MINI_CHAIN_TEST
    /* The larger signed body needs 69 more single-line reads than the
     * returning program. Allow another second on fetch only. The claim,
     * per-command limits, and absolute command count stay unchanged. */
    if(r->job && r->job->phase==FETCH) visit+=1000000;
#endif
    return r->flat<1024 && t<visit && t-r->start<limit &&
           (timer[0]&~FLAG)==TICK && !(sys[0x68/4]&4) &&
           sys[0x28/4]==0x8005 && sys[0x5c/4]==0x8c1d;
}
static SdResult bounded(void *p,SdCommand *q) {
    Reader *r=p;
    /* The slot is the first member. The low-level driver and the
     * independent command limit both see this same allocation. */
#ifdef MINI_CARD_TRIAL
    if(++r->commands>440 || (q->write && q->code!=24)) return SD_PROTECTED;
#else
    if(q->write || ++r->commands>440) return SD_PROTECTED;
#endif
    switch(q->code) {
        case 0: case 2: case 3: case 7: case 8: case 9:
        case 13: case 17: case 41: case 55: break;
#ifdef MINI_CARD_TRIAL
        case 24:
            if(!r->permit || q->argument!=r->permit || q->bytes!=512 ||
               !q->write || q->write!=r->frame || q->read) return SD_PROTECTED;
            r->permit=0;
            break;
#endif
        default: return SD_PROTECTED;
    }
#ifdef MINI_CARD_TRIAL
    /* Finish charging time to the previous command before changing its
     * limit. Reserve the entire write allowance before sending data. */
    if(!active(r) || (q->code==24 && r->us>=SESSION_US-WRITE_US) ||
       !gp_watchdog_checkpoint()) return SD_REMOVED;
    r->cmd=q->code;
#else
    r->cmd=q->code;
    if(!active(r) || !gp_watchdog_checkpoint()) return SD_REMOVED;
#endif
    r->start=r->us;
    return r->send(p,q);
}

static bool sector(Reader *r,Blocks *disk,u32 index,u8 *data) {
    if(!disk->read || index>=disk->count || !disk->read(disk->user,index,data,1)) return false;
    return active(r);
}

#ifdef MINI_CARD_TRIAL
/* This experiment accepts only the observed clean FAT32 layout. Check
 * the media signature and both status bits on each copy before any write. */
static bool clean(const u8 *b) {
    return (read32(b)&0x0fffffffu)==0x0ffffff8u &&
           (read32(b+4)&0x0fffffffu)==0x0fffffffu;
}
/* Neither the root nor the file may continue into a second cluster. */
static bool single(Reader *r,Blocks disk,u32 fat,u32 span,u32 cluster,u8 *b) {
    u32 a=fat+cluster/128,offset=4*(cluster%128);
    if(!sector(r,&disk,a,b) || (cluster==2 && !clean(b))) return false;
    u32 mark=read32(b+offset)&0x0fffffffu;
    return mark>=0x0ffffff8u && sector(r,&disk,a+span,b) &&
           (cluster!=2 || clean(b)) && (read32(b+offset)&0x0fffffffu)==mark;
}
#ifdef MINI_CHAIN_TEST
/* The second cluster can be anywhere. It must agree in both copies and
 * match on the second visit before reserving this specific launch. */
static bool pair(Reader *r,Blocks disk,u32 table,u32 span,u32 base,u32 clusters,
                 u32 target,u8 *b) {
    u32 sector_id=table+target/128,offset=4*(target%128);
    if(!sector(r,&disk,sector_id,b)) return false;
    u32 next=read32(b+offset)&0x0fffffffu;
    if(next<=2 || next-2>=clusters || next==target ||
       !sector(r,&disk,sector_id+span,b) || (read32(b+offset)&0x0fffffffu)!=next ||
       !single(r,disk,table,span,next,b)) return false;
    u32 address=base+(next-2)*64;
    if(r->job->phase==FETCH) r->job->second=address;
    return address==r->job->second && address<=disk.count-64;
}
/* Keep the single-cluster profile's original address arithmetic. */
static u32 file_sector(const Bundle *job,u32 base,u32 n) {
    return n>=64 ? job->second+(n-64) : base+n;
}
#else
#define file_sector(job,base,n) ((base)+(n))
#endif
static bool use_file(Reader *r,Blocks disk,u32 base,u8 *b) {
    Bundle *job=r->job;
    SdCard *card=disk.user;
    if(!card->block_address || !disk.write || !disk.sync || base>disk.count-64 ||
       !bundle_location(job,base,card->id)) return false;
    r->phase=10;
    if(!sector(r,&disk,base,b) || !bundle_header(job,b)) return false;
    r->phase=11;
    for(unsigned n=CLAIM_AT;n<BUNDLE_SECTORS;n++) {
        if(!sector(r,&disk,file_sector(job,base,n),b) || !bundle_expected(job,n,b)) return false;
    }
    if(job->phase==FETCH) {
        r->phase=12;
        for(unsigned n=0;n<job->size/512;n++)
            if(!sector(r,&disk,file_sector(job,base,1+n),job->code+512*n)) return false;
        return true;
    }
    r->phase=13;
    unsigned n=job->phase==CLAIM?CLAIM_AT:RESULT_AT;
    if(!sector(r,&disk,file_sector(job,base,n),b) || !bundle_expected(job,n,b)) return false;
    if(!bundle_output(job,job->frame)) return false;
    r->permit=file_sector(job,base,n);
    r->frame=job->frame;
    r->phase=14;
    if(!disk.write(disk.user,file_sector(job,base,n),r->frame,1) || r->permit ||
       !disk.sync(disk.user) || !active(r)) return false;
    r->phase=15;
    return sector(r,&disk,file_sector(job,base,n),b) && same(b,r->frame,512);
}
#endif

/* Only the first partition and one complete root directory. */
static bool locate(Reader *r,Blocks disk,u8 *b) {
    r->phase=6;
    if(!sector(r,&disk,0,b) || read16(b+510)!=0xaa55 ||
       (b[450]!=0x0b && b[450]!=0x0c)) return false;
    const u32 first=read32(b+454),count=read32(b+458);
    if(!first || first>=disk.count || count>disk.count-first || count<65536) return false;
    r->phase=7;
    if(!sector(r,&disk,first,b) || read16(b+510)!=0xaa55 ||
       read16(b+11)!=512 || b[13]!=64 || b[16]!=2 || read16(b+17) ||
       read16(b+22) || read32(b+32)>count) return false;
    const u32 length=read32(b+32),reserved=read16(b+14),fat=read32(b+36),root=read32(b+44);
    if(!reserved || reserved>=length || !fat || fat>(length-reserved)/2) return false;
    const u32 start=reserved+2*fat,clusters=(length-start)/64;
    if(root<2 || root-2>=clusters || clusters<65525 || fat<(clusters+129)/128) return false;
    const u32 base=first+start;
#ifdef MINI_CARD_TRIAL
    u32 serial=read32(b+67);
    if(r->job->phase==FETCH) r->job->volume=serial;
    if(!serial || serial!=r->job->volume || disk.count!=61071360 || first!=8192 || count!=61063168 ||
       length!=count || reserved!=1478 || fat!=7453 || root!=2 ||
       read16(b+40) || read16(b+42) || b[65] ||
       !single(r,disk,first+reserved,fat,root,b)) return false;
#endif
    r->phase=8;
    u32 target=0;
#ifdef MINI_CHAIN_TEST
    u32 log=0;
#endif
    for(unsigned i=0;i<64;i++) {
        if(!sector(r,&disk,base+(root-2)*64+i,b)) return false;
        for(unsigned j=0;j<512;j+=32) {
            const u8 *e=b+j;
            if(!e[0]) goto scanned;
#ifdef MINI_CARD_TRIAL
#ifdef MINI_CHAIN_TEST
            if(same(e,"HMBOOT  ID ",11)) {
                if(log || (e[11]&~32) || read32(e+28)!=32768) return false;
                log=((u32)read16(e+20)<<16)|read16(e+26);
                if(log<=2 || log-2>=clusters) return false;
                continue;
            }
            if(!same(e,"HTSTAGE ID ",11)) continue;
#else
            if(!same(e,"HTSTART ID ",11)) continue;
#endif
            if(target || (e[11]&~32) || read32(e+28)!=BUNDLE_SECTORS*512) return false;
#else
            if(!same(e,"HRBOOT  ID ",11)) continue;
            if(target || e[11]&0xd8 || read32(e+28)!=512) return false;
#endif
            target=((u32)read16(e+20)<<16)|read16(e+26);
            if(target<2 || target-2>=clusters || target==root) return false;
        }
    }
    return false;
scanned:
    r->phase=9;
#ifdef MINI_CARD_TRIAL
#ifdef MINI_CHAIN_TEST
    if(!target || !log || log==target ||
       !pair(r,disk,first+reserved,fat,base,clusters,target,b) ||
       !single(r,disk,first+reserved,fat,log,b)) return false;
    u32 journal=base+(log-2)*64;
    if(r->job->phase==FETCH) r->job->log=journal;
    return journal==r->job->log && journal!=r->job->second &&
#else
    return target && single(r,disk,first+reserved,fat,target,b) &&
#endif
           use_file(r,disk,base+(target-2)*64,b);
#else
    if(!target || !sector(r,&disk,base+(target-2)*64,b)) return false;
    r->phase=10;
    return same(b+288,"HMRT",4) && read32(b+508)==fingerprint(b,508) &&
           same(b+256,(const void *)hmb,MINI_B_BYTES);
#endif
}

#ifdef MINI_CARD_TRIAL
bool bundle_access(Bundle *job,u8 *result) {
    u8 b[512];
#else
bool rescue_load(u8 *b,u8 *result) {
#endif
    result[0]='S'; result[1]=1;
    u32 attr=pins[3], pull=pins[1], mux=*route;
    u32 issues=0;
    if(sys[4]!=0xffff || (sys[0x68/4]&4) || sys[0x5c/4]!=0x8c1d ||
       sys[0x28/4]!=0x8005) issues|=1;
    if(pins[2]&CONTACTS) issues|=2;
    if(sd[6]&ENABLE) issues|=4;
    if(sd[5]&BUSY) issues|=8;
    if(sd[7]) issues|=16;
    if(timer[0]&~FLAG) issues|=32;
    if(timer[2]) issues|=64;
    if((mux&ROUTE) && ((mux&ROUTE)!=ROUTE || (attr&CONTACTS)!=2 || (pull&CONTACTS)!=0x3d))
        issues|=128;
    if(issues) {
        result[2]=issues;
        result[3]=pins[2]&CONTACTS;
        store32(result+4,timer[0]|(timer[2]<<16));
        store32(result+8,(sd[5]&0xffff)|(sd[6]<<16));
        return false;
    }
    if(!gp_watchdog_checkpoint()) return false;
    Reader r={.phase=2};
    SdCard card={0};
    bool ok=false,configured=false,routed=false;
    timer[0]=TICK|FLAG;
    if((timer[0]&~FLAG)!=TICK) goto finish;
    r.last=timer[4];
    r.phase=3;
    if(!(mux&ROUTE)) {
        routed=true;
        pins[3]=(attr&~CONTACTS)|2;
        pins[1]=(pull&~CONTACTS)|0x3d;
        *route=mux|ROUTE;
    }
    if((pins[3]&CONTACTS)!=2 || (pins[1]&CONTACTS)!=0x3d || (*route&ROUTE)!=ROUTE)
        goto finish;
    r.slot=(GpSlot){&r,elapsed,active,144000000,0};
    SdBus bus=gp_sd(&r.slot,1,400000);
    r.send=bus.send;
    bus.send=bounded;
    r.phase=4;
    if(!r.send || !bus.wait_ms(bus.user,2) || !active(&r)) goto finish;
    configured=true;
    r.phase=5;
    if(!sd_start(&card,bus)) goto finish;
    Blocks disk=sd_device(&card);
#ifdef MINI_CARD_TRIAL
    r.job=job;
#else
    disk.write=NULL;
#endif
    if(!locate(&r,disk,b)) goto finish;
    r.phase=11;
#ifdef MINI_CARD_TRIAL
    r.phase=16;
#endif
    ok=disk.sync && disk.sync(disk.user) && active(&r);
finish:
    result[1]=r.phase;
    result[2]=r.cmd;
    result[3]=card.error;
    store32(result+4,sd[5]);
    store32(result+8,r.us);
    if(configured && (sd[6]&ENABLE)) {
        sd[6]&=~ENABLE;
        if(sd[6]&ENABLE) ok=false;
    }
    if(routed) {
        *route=mux;
        pins[1]=pull;
        pins[3]=attr;
    }
    timer[0]=FLAG;
    if(!gp_watchdog_checkpoint()) return false;
    return ok && !(timer[0]&~FLAG);
}
