/* A short read-only exchange through v008's existing disk-mode callback.
 * One fixed response on the current boot only. No raw memory access from
 * USB, writes, access to the snapshot itself or changes to drive commands. */
#include "legacy.h"
#if PROFILE!=8 || !defined(COMBINED_CHECKS)
#error Only the verified v008 check module may use this interface
#endif

extern u8 snapshot_entry[] __attribute__((visibility("hidden")));
#define REGISTER ((void(*)(void(*)(void)))0x2ae8c)
#define DESCRIPTOR ((void(*)(unsigned,const u8*))0x2aeec)
#define USB_START ((int(*)(u32))0x89eac)
#define TRANSMIT ((int(*)(const u8*,unsigned))0x888e0)
#define INSTALL (*(volatile u32 *)0x6730)
#define HANDLER (*(const volatile u32 *)0x119980)
#define CONTEXT ((volatile const u32 *)0x11a2c0)
#define PENDING (*(volatile u32*)0x11a2ec)
#define TOKEN ((const volatile u8 *)0x11a2f0)
#define BEFORE (0xeb000000u|((0x89eac-0x6738)/4))

/* 0..16383 is code. The optional two-pass snapshot uses 16384..32831.
 * The last 64 bytes are reserved here and initialized on this boot. */
static u8 *record(void) {return snapshot_entry+65536-64;}
static bool valid_report(const u8 *data) {
    return same(data,"HMSI",4) && data[4]==1 && data[5]==8 && data[11]=='D' &&
           fingerprint(data,60)==read32(data+60);
}
static void reply(void) {
    static const u8 query[8]={0xc0,0x4a,1,0,0x4d,0x48,64,0};
    for(unsigned i=0;i<8;i++) if(TOKEN[i]!=query[i]) return;
    if(!valid_report(record())) return;
    PENDING=0;
    TRANSMIT(record(),64);
}
static int start(u32 arg) {
    static const u8 name[24] __attribute__((aligned(4)))={
        24,3,'H',0,'a',0,'c',0,'k',0,'m',0,'e',0,'r',0,'a',0,' ',0,'I',0,'D',0};
    INSTALL=BEFORE;
    if(arg==0xe00a8 && !HANDLER && CONTEXT[0]==0xffd14 && CONTEXT[1]==0xffd28 &&
       CONTEXT[6]==0xf3746 && valid_report(record())) {
        DESCRIPTOR(9,name);
        REGISTER(reply);
    }
    return USB_START(arg);
}
void offer_live_id(void) {
    if(!valid() || absent() || !valid_report(record()) || INSTALL!=BEFORE ||
       fingerprint((const u8*)0x2ae8c,12)!=0x164b5518 ||
       fingerprint((const u8*)0x2aeec,132)!=0x5b39df7d ||
       fingerprint((const u8*)0x2aa74,528)!=0xd15fd38c ||
       fingerprint((const u8*)0x2acdc,48)!=0xb1cafa9c ||
       fingerprint((const u8*)0x6670,204)!=0xccb62cf8 ||
       fingerprint((const u8*)0x888e0,200)!=0xa4fdf788 ||
       fingerprint((const u8*)0x89eac,44)!=0xd1b3f107) return;
    INSTALL=0xeb000000u|((((u32)start-0x6738)>>2)&0xffffff);
}
void preserve_live_id(const u8 *data) {bytes(record(),data,64);}
