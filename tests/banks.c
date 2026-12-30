/* Same entry point on the host and ARM. The board in this test has
 * deliberately fictitious hardware codes and randomly generated trust. */
#include "boot.h"
#ifdef HOST_TEST
#include <stdio.h>
#include <stdlib.h>
#include <assert.h>
#include <string.h>
#define CHECK(x) assert(x)
#else
#define CHECK(x) do { if(!(x)) return __LINE__; } while(0)
#endif

#include "fake_banks.h"

u32 exercise_arm(const u8 *test_key,const u8 *prior,const u8 *newer) {
    model(test_key,prior);
    Choice start,trial,reboot;
    CHECK(boot_choose(&loader,true,&start)==FW_OK && !start.trial && start.bank==0);
    CHECK(boot_stage(&loader,&start,newer,SIZE)==FW_OK);
    CHECK(boot_choose(&loader,true,&trial)==FW_OK && trial.trial && trial.bank==1);
    CHECK(boot_load(&loader,&trial,ram,sizeof ram)==FW_OK && same(ram,newer+FW_HEADER,SIZE-FW_HEADER));
    CHECK(boot_confirm(&loader,&trial,complete)==FW_OK);
    CHECK(boot_choose(&loader,true,&reboot)==FW_OK && !reboot.trial && reboot.bank==1);
    CHECK(!violation && reboot.release.build==2);
    return 0x484d4657;
}
#ifdef HOST_TEST
static u8 key[32],old[SIZE],next[SIZE],newer[SIZE],other[FW_MAX+FW_HEADER];
static unsigned faulty_bank,faulty_offset,skip;
static int bad_kind;
static bool injected;
static bool faulty_read(void *ctx,unsigned b,u32 off,void *dst,u32 n) {
    if(!read_bytes(ctx,b,off,dst,n)) return false;
    if(injected || b!=faulty_bank || off!=faulty_offset) return true;
    if(skip) { --skip; return true; }
    injected=true;
    if(bad_kind==0) return false;
    ((u8*)dst)[n/2]^=1;
    return true;
}
static void read_failures(void) {
    const u32 positions[]={0,FW_CODE,FW_CODE+1024,256,512,768};
    for(faulty_bank=0;faulty_bank<2;faulty_bank++)
    for(unsigned pass=0;pass<2;pass++)
    for(bad_kind=0;bad_kind<2;bad_kind++) {
        for(unsigned i=0;i<sizeof positions/sizeof positions[0];i++) {
            model(key,old);
            Choice good={0},same_bank;
            CHECK(boot_choose(&loader,false,&good)==FW_OK);
            CHECK(boot_stage(&loader,&good,newer,SIZE)==FW_OK);
            int before=mutations;
            faulty_offset=positions[i];injected=false;skip=pass;
            loader.banks.read=faulty_read;
            Update status=boot_stage(&loader,&good,next,SIZE);
            CHECK(injected && mutations==before && status==FW_STORAGE);
            CHECK(boot_choose(&loader,true,&same_bank)==FW_OK && same_bank.trial &&
                  same_bank.release.build==2);
        }
    }
    puts("PASS  48 read failures or mismatches across both banks leave the pending release intact");
}
static void load_failures(void) {
    for(bad_kind=0;bad_kind<2;bad_kind++) {
        for(faulty_bank=0;faulty_bank<2;faulty_bank++) {
            model(key,old);
            Choice good,chosen;
            CHECK(boot_choose(&loader,false,&good)==FW_OK);
            CHECK(boot_stage(&loader,&good,newer,SIZE)==FW_OK);
            faulty_offset=FW_CODE;injected=false;skip=1;
            loader.banks.read=faulty_read;
            memset(ram,0x55,sizeof ram);
            bool allow_trial=faulty_bank==1;
            Update status=boot_load_best(&loader,allow_trial,&chosen,ram,sizeof ram);
            CHECK(injected && !violation);
            if(allow_trial) {
                CHECK(status==FW_OK && !chosen.trial && chosen.bank==0);
                CHECK(same(ram,old+FW_HEADER,SIZE-FW_HEADER));
                CHECK(boot_choose(&loader,true,&chosen)==FW_OK && chosen.bank==0);
            } else {
                CHECK(status==FW_HASH);
                CHECK(boot_choose(&loader,true,&chosen)==FW_OK && chosen.trial);
            }
            for(unsigned i=allow_trial?SIZE-FW_HEADER:0;i<sizeof ram;i++) CHECK(!ram[i]);
        }
    }
    puts("PASS  Failed RAM load falls back to a confirmed release only, failed bytes cleared");
}
static void guards(void) {
    model(key,old);
    Release r;
    Choice start,q;
    CHECK(boot_choose(&loader,true,&start)==FW_OK);
    for(int i=0;i<256;i++) {
        newer[i]^=1;
        CHECK(boot_stage(&loader,&start,newer,SIZE)!=FW_OK && mutations==0);
        newer[i]^=1;
    }
    newer[SIZE-1]^=1;
    CHECK(boot_stage(&loader,&start,newer,SIZE)==FW_HASH);
    newer[SIZE-1]^=1;
    CHECK(boot_stage(&loader,&start,newer,SIZE-1)==FW_TRUNCATED);
    CHECK(boot_stage(&loader,&start,old,SIZE)==FW_NOT_NEWER);
    load("build/updates/other.hmx",other,SIZE);
    CHECK(boot_stage(&loader,&start,other,SIZE)==FW_INCOMPATIBLE);
    load("build/updates/duplicate.hmx",other,SIZE);
    CHECK(boot_stage(&loader,&start,other,SIZE)==FW_HEADER_BAD);
    load("build/updates/untrusted.hmx",other,SIZE);
    CHECK(boot_stage(&loader,&start,other,SIZE)==FW_SIGNATURE);
    consent=false;
    CHECK(boot_stage(&loader,&start,newer,SIZE)==FW_UNAPPROVED);
    consent=true;power_good=false;
    CHECK(boot_stage(&loader,&start,newer,SIZE)==FW_POWER);
    power_good=true;loader.trust.qualified=false;
    CHECK(boot_stage(&loader,&start,newer,SIZE)==FW_UNKNOWN && !mutations);
    loader.trust.qualified=true;
    loader.trust.hardware.display=0x9107;
    CHECK(release_check(loader.trust,newer,SIZE,&r)==FW_INCOMPATIBLE && !mutations);
    loader.trust.hardware=(Hardware){0xf00d,0x9732,0x9107,2048};
    CHECK(release_check(loader.trust,newer,SIZE,&r)==FW_OK);
    CHECK(boot_choose(&loader,true,&q)==FW_FALLBACK_MISSING);
    model(key,old);
    CHECK(boot_stage(&loader,&start,newer,SIZE)==FW_OK);
    CHECK(boot_stage(&loader,&start,next,SIZE)==FW_PENDING);
    CHECK(boot_choose(&loader,false,&q)==FW_OK && !q.trial && !q.bank);
    power_good=false;
    CHECK(boot_choose(&loader,true,&q)==FW_OK && !q.trial && !q.bank);
    power_good=true;
    CHECK(boot_choose(&loader,true,&q)==FW_OK && q.trial && q.bank==1);
    Startup unhealthy=complete;
    unhealthy.first_frame=false;
    CHECK(boot_confirm(&loader,&q,unhealthy)==FW_TEST_FAILED);
    CHECK(boot_choose(&loader,true,&q)==FW_OK && !q.trial && q.bank==0);
    CHECK(boot_load(&loader,&q,ram,1)==FW_HASH);
    CHECK(!ram[0] && !violation);
    bank[0][FW_CODE]^=1;
    CHECK(boot_choose(&loader,true,&q)==FW_FALLBACK_MISSING);
    CHECK(boot_stage(&loader,&start,newer,SIZE)==FW_FALLBACK_MISSING);
}
static void interruptions(unsigned total) {
    for(failure=0;failure<3;failure++) for(unsigned cut=1;cut<=total;cut++) {
        model(key,old);
        u32 before=fingerprint(bank[0],FW_BANK_BYTES);
        Choice original,attempt,after;
        CHECK(boot_choose(&loader,true,&original)==FW_OK);
        interrupt_at=cut;
        if(boot_stage(&loader,&original,newer,SIZE)==FW_OK &&
           boot_choose(&loader,true,&attempt)==FW_OK && attempt.trial)
            CHECK(boot_confirm(&loader,&attempt,complete)!=FW_OK);
        CHECK(!violation && mutations==(int)cut && fingerprint(bank[0],FW_BANK_BYTES)==before);
        power_good=true;interrupt_at=0;
        CHECK(boot_choose(&loader,true,&after)==FW_OK && after.bank==0 && !after.trial);
        CHECK(boot_load(&loader,&after,ram,sizeof ram)==FW_OK && !memcmp(ram,old+256,SIZE-256));
    }
}
int main(void) {
    load("build/updates/test.pub",key,32);
    load("build/updates/old.hmx",old,SIZE);
    load("build/updates/new.hmx",newer,SIZE);
    load("build/updates/next.hmx",next,SIZE);
    read_failures();
    load_failures();
    guards();
    CHECK(exercise_arm(key,old,newer)==0x484d4657);
    unsigned operations=mutations;
    interruptions(operations);
    CHECK(exercise_arm(key,old,newer)==0x484d4657);
    Choice running,q;
    CHECK(boot_choose(&loader,true,&running)==FW_OK && running.bank==1);
    protected_bank=1;
    load("build/updates/maximum.hmx",other,sizeof other);
    CHECK(boot_stage(&loader,&running,other,sizeof other)==FW_OK);
    CHECK(boot_choose(&loader,true,&q)==FW_OK && q.trial && q.bank==0 && q.release.build==7);
    CHECK(boot_load(&loader,&q,ram,sizeof ram)==FW_OK && !memcmp(ram,other+256,sizeof ram));
    CHECK(boot_confirm(&loader,&q,complete)==FW_OK && !violation);
    bank[0][FW_CODE+FW_MAX-1]^=0x20;
    CHECK(boot_choose(&loader,true,&q)==FW_OK && q.bank==1 && q.release.build==2);
    printf("PASS  Signed releases, %u flash interruptions, maximum payload, both banks, failed first frame and automatic return\n",operations*3);
}
#endif
