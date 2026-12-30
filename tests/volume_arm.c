#include "library.h"
#include "sensor.h"
#include "usb_disk.h"

static UsbDisk disk;
static u8 packet[512];
static bool usb_loopback(Volume *volume) {
    u32 last=volume->io.count-1;
    u8 cmd[31]={0},status[13];
    store32(cmd,0x43425355);
    store32(cmd+4,0xd0182a4d);
    store32(cmd+8,512);
    cmd[12]=128;
    cmd[14]=10;
    cmd[15]=0x28;
    for(int i=0;i<4;i++) cmd[17+i]=last>>(24-i*8);
    cmd[23]=1;
    if(!disk_attach(&disk,volume,64) || !disk_out(&disk,cmd,31)) return false;
    for(unsigned i=0;i<512;i+=64) if(disk_in(&disk,packet+i,64)!=64) return false;
    if(disk_in(&disk,status,13)!=13 || status[12] || read32(status+8)) return false;
    cmd[12]=0;
    cmd[15]=0x2a;
    if(!disk_out(&disk,cmd,31)) return false;
    for(unsigned i=0;i<512;i+=64) if(!disk_out(&disk,packet+i,64)) return false;
    return disk_in(&disk,status,13)==13 && !status[12] && !read32(status+8) && !volume->changed;
}
static Volume v;
static Library library;
static Camera c;
static u8 input[CFG_V2];
static bool present(void *p) { return p==&v; }
/* These external sector callbacks are the only simulated peripherals. */
#define getsector ((bool (*)(void *,u32,void *,u32))0x7ff100)
#define putsector ((bool (*)(void *,u32,const void *,u32))0x7ff200)
u32 exercise_arm(u32 sectors) {
    camera_init(&c);
    Clock t={2026,12,29,12,51,42};
    Blocks b={&v,sectors,present,getsector,putsector,present};
    if(!storage_begin(&v,b,t) || !storage_mount(&v)) return 1;
    if(!library_scan(&library,&v) || library.count!=2) return 2;
    if(!library_settings(&v,&c.settings,input) || c.settings.generation!=2) return 3;
    c.settings.prefs.photo_stamp=STAMP_DATE;
    if(!library_store(&v,&c.settings)) return 4;
    if(!usb_loopback(&v) || library_delete(&library,0)) return 5;
    if(!disk_detach(&disk) || !library_settings(&v,&c.settings,input)) return 6;
    if(c.settings.prefs.photo_stamp!=STAMP_DATE || c.settings.generation!=3) return 7;
    if(!library_scan(&library,&v) || !library_clear(&library)) return 8;
    if(!storage_host(&v)) return 9;
    return 0x484d5041;
}
