/* Use the active camera bus only when the legacy interface matches.
 * Page selection is for the running SP driver, never cold identification. */
#ifndef HM_IDENTITY_BUS_H
#define HM_IDENTITY_BUS_H
#include "legacy.h"
#include "sensor.h"
#define GET_REG ((int (*)(const u8 *,u32,u16 *))0x2d85c)
#define SET_BANK ((int (*)(const u8 *,u32,u32))0x2d834)

enum { CONTEXT=EXPECT(0x10846c,0x108174), ADDRESS=EXPECT(SP_ADDR,OV_ADDR), BITS=EXPECT(8,16) };
static bool bus_matches(void) {
    const u8 *c=(const u8*)CONTEXT;
    return read32(c)==0x00120011 && c[6]==0 && c[7]==BITS && c[8]==8 && c[9]==ADDRESS*2 &&
        fingerprint((const u8 *)0x2d85c,48)==0xe2392ce6 &&
        fingerprint((const u8 *)0x2d9c4,48)==0x93fb499a &&
        fingerprint((const u8 *)0x2d834,48)==0x2da4968a &&
        fingerprint((const u8 *)0x2d790,48)==0x321d53b8 &&
        fingerprint((const u8 *)0x2d508,48)==0x5eb6de9b &&
        fingerprint((const u8 *)0x2d600,48)==0x74d34080 &&
        fingerprint((const u8 *)0x2d6c8,48)==0x1a7c414a;
}
static int read_address(void *ctx,unsigned addr,unsigned bits,unsigned reg) {
    u16 reply=0xffff;
    if(addr!=ADDRESS || bits!=BITS || GET_REG(ctx,reg,&reply)<0 || reply>255) return -1;
    return reply;
}
#if (defined(OWNER_SP_BENCH) || defined(HYBRID_RUNNING)) && PROFILE==8
static bool bank(void *ctx,unsigned page) {
    return page<=2 && SET_BANK(ctx,0xfd,page)==0;
}
#endif
#endif
