/* This bridge runs only on a documented, already-installed Hackmera loader.
 * Do not hold up the mount task. Its return is required to start the normal
 * periodic system services. Do not change any watchdog or power controls.
 * All addresses below belong to a single verified legacy build in RAM. */
#include "legacy.h"
#if PROFILE!=8 || !defined(COMBINED_CHECKS)
#error Unsupported legacy menu
#endif

void read_sensor(u8 *buffer);
void read_installed(u8 *buffer);
void preserve_live_id(const u8 *data);
void offer_live_id(void);
extern u8 snapshot_entry[] __attribute__((visibility("hidden")));

#define MENU_CALL (*(volatile u32 *)0x6388)
enum { BEFORE=0xeb0223de, MENU=0x10d };
#define POST ((int(*)(u32,u32))0x8f308)

static bool on_battery(void) {
    return !(*(volatile const u32 *)0xd0000068 & 4);
}
bool service_ready(void) {
    return on_battery() && !absent() && *(volatile const u8 *)0x10cd21==5 &&
           *(volatile const u16 *)0x110dde==0x100;
}

static bool same_request(u8 *buffer) {
    u8 *request=buffer+128;
    int fd=open_sd("C:\\HMSENSE.REQ",0);
    if(fd<0) return false;
    bool ok=read_sd(fd,request,64)==64 && read_sd(fd,request+64,1)==0;
    return close_sd(fd)==0 && ok && same(request,buffer+256,64);
}
/* This value is the display reply cached by v008 at startup. Sample it
 * across mount and menu entry without touching the live display bus. */
static u16 display_id(void) {
    return *(const volatile u16 *)0x107dfa;
}
static bool store_report(u8 *buffer,u16 menu_display) {
    static const char name[]="C:\\HMSENSE.ID";
    if(!service_ready() || !same_request(buffer) ||
#ifdef RESERVED_OUTPUTS
       !reserved(name,buffer+256,buffer+128,64) ||
#else
       exists(name) ||
#endif
       !same(buffer,"HMSI",4) || fingerprint(buffer,60)!=read32(buffer+60) ||
       !service_ready()) return false;
    if(buffer[11]!='D' || read16(buffer+20) || read16(buffer+22)) return false;
    store16(buffer+20,menu_display);
    store16(buffer+22,display_id());
    store32(buffer+60,fingerprint(buffer,60));
    int fd=open_sd(name,RESULT_MODE);
    if(fd<0) return false;
    bool ok=write_sd(fd,buffer,64)==64;
    if(close_sd(fd)!=0 || !ok || absent()) return false;
    flush_sd(2);
    return service_ready();
}

/* One call, restoring the original menu route before any file access. This
 * callback uses the legacy application's normal pre-menu notification, like
 * the audio extension in the corresponding Hackmera release. */
static int ready_for_menu(u32 queue,u32 menu) {
    MENU_CALL=BEFORE;
    u8 *data=snapshot_entry+16384;
    if(menu==MENU && service_ready()) {
        u16 menu_display=display_id();
        for(int i=0;i<8;i++) yield_tick(1);
        if(store_report(data,menu_display)) {
            preserve_live_id(data);
            read_installed(data);
            if(service_ready()) offer_live_id();
        }
    }
    return POST(queue,menu);
}
void snapshot(u8 *buffer) {
    if(buffer!=snapshot_entry+16384 || !valid() || !on_battery() || absent() ||
       MENU_CALL!=BEFORE || *(volatile const u32 *)0x6514!=MENU ||
       fingerprint((const u8*)0x6488,48)!=0x147478fc ||
       fingerprint((const u8*)0x8f308,48)!=0xbd3c10cd ||
#ifdef RESERVED_OUTPUTS
       !exists("C:\\HMSENSE.ID")) return;
#else
       exists("C:\\HMSENSE.ID")) return;
#endif
    clear(buffer,64);
    read_sensor(buffer);
    if(!same(buffer,"HMSI",4) || absent() || !on_battery() || MENU_CALL!=BEFORE) return;
    if(fingerprint(buffer,60)!=read32(buffer+60)) return;
    buffer[11]='D';
    store16(buffer+18,display_id());
    store32(buffer+60,fingerprint(buffer,60));
    MENU_CALL=0xeb000000u|((((u32)ready_for_menu-0x6390)>>2)&0xffffff);
}
