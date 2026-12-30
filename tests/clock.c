#include "usb.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

typedef struct {
    u32 seconds,writes;
    int delay;
    bool stopped,blocked;
} Device;
static bool sample(void *ctx,u32 *seconds) {
    Device *clock=ctx;
    *seconds=clock->seconds;
    return !clock->stopped;
}
static bool adjust(void *ctx,u32 seconds) {
    Device *clock=ctx;
    if(clock->blocked) return false;
    clock->seconds=seconds+clock->delay;
    clock->writes++;
    return true;
}
static void seal(u8 *p) {
    u32 crc=~0u;
    for(int k=0;k<28;k++) {
        crc^=p[k];
        for(int b=0;b<8;b++) crc=crc&1?(crc>>1)^0xedb88320u:crc>>1;
    }
    store32(p+28,~crc);
}
static u8 read_request[8]={0xc0,0x48,1,0,0,0,64,0};
static u8 write_request[8]={0x40,0x54,1,0,0,0,32,0};
static int change(Usb *u,const u8 *p) {
    return usb_control(u,write_request,p,32,NULL,0);
}
static void years(void) {
    Clock t;
    u32 seconds;
    assert(!calendar_decode(0,1999,&t));
    assert(!calendar_decode(~0u,2025,&t));
    assert(!calendar_encode((Clock){2026,2,29,0,0,0},2025,&seconds));
    assert(!calendar_encode((Clock){2024,2,29,0,0,0},2025,&seconds));
    assert(calendar_encode((Clock){2025,1,1,0,0,0},2025,&seconds) && !seconds);
    for(u32 date=0;date<36525;date++) {
        u32 value=date*86400+86399;
        assert(calendar_decode(value,2000,&t) && t.hour==23 && t.minute==59 && t.second==59);
        assert(calendar_encode(t,2000,&seconds) && seconds==value);
    }
    assert(t.year==2099 && t.month==12 && t.day==31);
}
static void transfers(Usb *u,Device *clock) {
    u8 p[32]={0},response[64];
    bytes(p,"HMT1",4);
    store32(p+4,u->info.sequence);
    store32(p+8,u->info.uptime);
    store32(p+16,900);
    store16(p+20,2028);
    p[22]=2;p[23]=29;p[24]=23;p[25]=59;p[26]=59;
    seal(p);
    for(int i=0;i<256;i++) {
        p[i>>3]^=1<<(i&7);
        assert(change(u,p)<0 && !clock->writes);
        p[i>>3]^=1<<(i&7);
    }
    u->info.uptime+=4;
    assert(change(u,p)<0);
    u->info.uptime-=4;
    u->info.sequence++;
    assert(change(u,p)<0);
    u->info.sequence--;
    u->disk.phase=BOT_OUT;
    assert(change(u,p)<0);
    u->disk.phase=BOT_COMMAND;
    p[22]=13;
    seal(p);
    assert(change(u,p)<0 && !clock->writes);
    p[22]=2;
    seal(p);
    clock->delay=1;
    assert(change(u,p)==0 && clock->writes==1);
    assert(change(u,p)<0 && clock->writes==1);
    assert(usb_control(u,read_request,NULL,0,response,64)==64);
    assert(read32(response+52)==900 && read16(response+30)==2028 &&
        response[32]==3 && response[33]==1 && !response[34] && !response[35] && !response[36]);
    store32(p+12,900);store32(p+16,901);seal(p);
    clock->blocked=true;
    assert(change(u,p)<0 && u->clock_receipt==900);
    clock->blocked=false;
    clock->delay=5;
    assert(change(u,p)<0 && u->clock_receipt==900);
    clock->stopped=true;
    assert(change(u,p)<0 && u->clock_receipt==900);
    assert(usb_control(u,read_request,NULL,0,response,64)==64 && !read16(response+30));
    u->rtc.adjust=NULL;
    assert(change(u,p)<0 && u->clock_receipt==900);
}
static int bridge(Usb *u) {
    /* Optional interop harness. A single byte R returns an IN data stage, W
     * consumes a 32-byte OUT data stage and returns a one-byte status. */
    u8 buffer[64];
    int op;
    while((op=getchar())!=EOF) {
        if(op=='R') {
            if(usb_control(u,read_request,NULL,0,buffer,64)!=64 || fwrite(buffer,1,64,stdout)!=64) return 1;
        } else if(op=='W') {
            if(fread(buffer,1,32,stdin)!=32) return 1;
            putchar(change(u,buffer)==0?1:0);
        } else return 1;
        if(fflush(stdout)) return 1;
    }
    return 0;
}
int main(int argc,char **argv) {
    Device clock={0};
    Camera camera={.attached=true,.card=true,.sensor_ready=true,.mode=USB_CARD,.battery=3};
    Volume card={.owner=COMPUTER_ACCESS,.session=1,.io.count=61071360};
    Usb usb={.camera=&camera,.configuration=1,.disk={.card=&card,.phase=BOT_COMMAND,.session=1},
             .info={.major=1,.sensor=0x140a,.board=1,.sequence=200,.uptime=100,.confirmed_boot=true},
             .rtc={&clock,sample,adjust,2025}};
    if(argc==2 && !strcmp(argv[1],"--bridge")) return bridge(&usb);
    years();
    transfers(&usb,&clock);
    puts("PASS  Clock, 36525 calendar dates, 256 corrupt messages, midnight, wrong device, stale write and failed readback");
}
