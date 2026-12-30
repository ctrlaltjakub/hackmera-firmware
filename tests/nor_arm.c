/* Exercise both consumers against the same physical address space. The
 * fixtures have fictitious board IDs, test keys and non-executable payloads. */
#include "gp_nor.h"
#define CHECK(e) do { if(!(e)) return 0xeeee0000|__LINE__; } while(0)
unsigned exercise_arm(unsigned test,const u8 *key,u8 *dst) {
    GpNor chip;
    if(!gp_nor_begin(&chip,test!=1)) return chip.active?9:0;
    Banks b=gp_bank_reader(&chip);
    Internal pocket=gp_pocket_reader(&chip);
    CHECK(b.read && !b.erase_bank && !b.page && !b.power_ok);
    CHECK(pocket.get && !pocket.put && !pocket.clear_slot);
    CHECK(!gp_nor_read(&chip,0,NULL,1));
    CHECK(!gp_nor_read(&chip,NOR_BYTES-1,dst,2));
    CHECK(!gp_nor_read(&chip,~1u,dst,8));
    CHECK(!gp_nor_read(&chip,2,dst,~0u));
    CHECK(!gp_nor_read(&chip,3,dst,0));
    CHECK(!b.read(&chip,2,0,dst,1));
    CHECK(!b.read(&chip,1,FW_BANK_BYTES-1,dst,2));
    CHECK(!b.read(&chip,0,~1u,dst,8));
    CHECK(!pocket.get(&chip,1,pocket.slot_bytes,dst,1));
    CHECK(!pocket.get(&chip,2,0,dst,4));
    if(test==3) {
        Loader l={.banks=b,.trust={{0xface,0x140a,0x9109,2048},key,true}};
        Choice c;
        if(boot_choose(&l,true,&c)!=FW_OK) return 7;
        CHECK(!c.trial && boot_load(&l,&c,dst,8192)==FW_OK);
        return 10+c.release.build;
    }
    if(test==4) {
        Pocket p;
        CHECK(pocket_scan(&p,pocket) && p.count==2);
        CHECK(pocket_get(&p,0,dst,1000) && pocket_get(&p,1,dst+1000,1000));
        CHECK(!pocket_delete(&p,0));
        return 6;
    }
    if(!gp_nor_read(&chip,0x12f9,dst+1,519)) {
        CHECK(!chip.active && !gp_nor_read(&chip,0,dst,1));
        return 2;
    }
    CHECK(gp_nor_read(&chip,NOR_BYTES-1,dst+520,1));
    gp_nor_end(&chip);
    CHECK(!chip.active && !b.read(&chip,0,0,dst,1));
    return 3;
}
