/* Exercise the complete path without a hardware flash backend. The optional
 * bridge accepts only setup packets for this isolated simulated device. */
#include "block_image.h"
#include "runtime.h"
#include <string.h>
#define CHECK(x) assert(x)
#include "fake_banks.h"

static Runtime unit;
static TestCard card;
static Choice running;
static unsigned time_ms;
static int battery=3;
static u8 old[SIZE],next[SIZE],key[32],request[44];
static u32 millis(void *unused) { (void)unused;return time_ms; }
static int sensor(void *unused,unsigned address,unsigned width,unsigned reg) {
    (void)unused;
    if(address!=SP_ADDR || width!=8) return -1;
    return reg==0xfd?0:reg==2?0x14:0x0a;
}
static bool start(void *unused,SensorKind kind) { (void)unused;return kind==SUPERPIX_140A; }
static const u8 *expose(void *unused,bool lamp,u8 *bytes) { (void)unused;(void)lamp;(void)bytes;return NULL; }
static bool link(void *unused,Usb *endpoint) { (void)unused;(void)endpoint;return true; }

static void step(unsigned keys) { time_ms+=30;runtime_step(&unit,keys,battery); }
static void press(unsigned k) { step(1u<<k);step(1u<<k);step(0);step(0); }
static void setup(void) {
    load("build/updates/test.pub",key,sizeof key);
    load("build/updates/old.hmx",old,SIZE);
    load("build/updates/new.hmx",next,SIZE);
    model(key,old);
    CHECK(boot_choose(&loader,true,&running)==FW_OK && !running.bank);
    Board b={.milliseconds=millis,.start=start,.sensor={.get=sensor},.expose=expose,.usb=link,
        .drive={0xffff,0xfffe,100,10,true},.loader=&loader,.running=&running,
        .info={.major=1,.patch=1,.board=0xface,.build=1,.confirmed_boot=true}};
    Volume v;
    Blocks blocks=make_image(&card,"build/update-test.img",131072);
    CHECK(storage_begin(&v,blocks,(Clock){2026,1,1,0,0,0}) && storage_format(&v,true));
    storage_lost(&v);
    CHECK(runtime_start(&unit,b,&blocks,3));
    time_ms=1000;step(0);
}
static int send(unsigned op,unsigned index,const u8 *payload,unsigned length) {
    u8 cmd[8]={0x40,op,1,0};
    store16(cmd+4,index);
    store16(cmd+6,length);
    return usb_control(&unit.usb,cmd,payload,length,NULL,0);
}
static unsigned status(void) {
    u8 cmd[8]={0xc0,0x49,1,0,0,0,64,0},data[64];
    CHECK(usb_control(&unit.usb,cmd,NULL,0,data,sizeof data)==64);
    CHECK(same(data,"HMA1",4) && read32(data+60)==usb_checksum(data,60));
    CHECK(read16(data+12)==0xface && read16(data+14)==0x140a && read16(data+16)==0x9109);
    CHECK(read32(data+8)==1 && read16(data+18)==2048 && read16(data+20)==1);
    CHECK(read32(data+36)==unit.usb.card_receipt && unit.usb.card_receipt);
    return data[22];
}
static void attach(void) {
    runtime_attach(&unit,true,true);
    CHECK(unit.camera.mode==USB_CARD && unit.published);
    u8 config[]={0,9,1,0,0,0,0,0};
    CHECK(!usb_control(&unit.usb,config,NULL,0,NULL,0));
    CHECK(status()==RECEIVE_IDLE);
}
static void begin(const u8 *image) {
    bytes(request,"HMUP",4);
    store32(request+4,unit.usb.info.sequence);
    store32(request+8,1);
    store32(request+12,read32(image+8));
    store32(request+16,SIZE);
    store32(request+20,123);
    store32(request+36,usb_checksum(request,36));
    store32(request+40,usb_checksum(image,SIZE));
    CHECK(!send(0x50,0,request,40));
    CHECK(status()==RECEIVING);
}
static void blocks(const u8 *image,unsigned count) {
    u8 packet[512];
    bytes(packet,request+20,16);
    for(unsigned i=0,pos=0;i<count && pos<SIZE;i++,pos+=FW_FRAGMENT) {
        unsigned n=SIZE-pos<FW_FRAGMENT?SIZE-pos:FW_FRAGMENT;
        bytes(packet+16,image+pos,n);
        CHECK(send(0x51,i+1,packet,n+16)<0);
        CHECK(!send(0x51,i,packet,n+16));
        CHECK(send(0x51,i,packet,n+16)<0);
    }
}
static void complete_transfer(const u8 *image) {
    begin(image);
    blocks(image,10);
    CHECK(status()==RECEIVED && !mutations);
    request[42]^=1;
    CHECK(send(0x52,0,request,44)<0);
    request[42]^=1;
    CHECK(!send(0x52,0,request,44) && status()==PRESENT_TO_OWNER);
    CHECK(!mutations);
}
static void remove_cable(void) {
    runtime_attach(&unit,false,true);
    CHECK(!mutations && storage_writable(&unit.media));
    step(0);
}
static void bridge(void) {
    /* The Android test sends USB setup bytes followed by OUT data. */
    u8 cmd[8],out[512],in[64];
    while(fread(cmd,1,8,stdin)==8) {
        unsigned n=read16(cmd+6);
        CHECK(n<=sizeof out);
        unsigned len=cmd[0]==0x40?n:0;
        if(len) CHECK(fread(out,1,len,stdin)==len);
        int result=usb_control(&unit.usb,cmd,len?out:NULL,len,in,sizeof in);
        putchar(result<0?255:result);
        if(result>0) CHECK(fwrite(in,1,result,stdout)==(unsigned)result);
        CHECK(!fflush(stdout));
    }
}
static void failure_cases(void) {
    Camera *c=&unit.camera;
    u8 bad[SIZE];
    for(unsigned i=0;i<=9;i++) {
        attach();begin(next);blocks(next,i);
        remove_cable();
        CHECK(c->mode==MENU && !unit.package_size);
    }
    attach();complete_transfer(next);
    CHECK(!send(0x53,0,request,40) && status()==RECEIVE_IDLE);
    remove_cable();CHECK(c->mode==MENU);
    attach();complete_transfer(next);usb_reset(&unit.usb,true);
    remove_cable();CHECK(c->mode==MENU);
    attach();complete_transfer(next);
    battery=2;step(0);
    remove_cable();CHECK(c->mode==MENU && c->notice==LOW_BATTERY);
    battery=3;step(0);
    for(int i=0;i<3;i++) {
        if(i==0) load("build/updates/other.hmx",bad,SIZE);
        if(i==1) load("build/updates/untrusted.hmx",bad,SIZE);
        if(i==2) { bytes(bad,next,SIZE);bad[SIZE-1]^=1; }
        attach();complete_transfer(bad);remove_cable();
        CHECK(c->mode==MENU && c->notice==UPDATE_FAILED && !unit.package_size);
    }
    attach();complete_transfer(next);remove_cable();
    CHECK(c->mode==REVIEW_UPDATE && !c->choice);
    press(SHUTTER);
    CHECK(c->mode==MENU && !unit.package_size);
    attach();complete_transfer(next);
    runtime_attach(&unit,false,true);
    press(DOWN); /* already held while unplugging */
    CHECK(!c->choice);
    press(DOWN);
    CHECK(c->choice);
    press(PLAY);
    CHECK(!mutations && c->mode==MENU && !unit.package_size);
    attach();complete_transfer(next);remove_cable();
    time_ms+=60001;step(0);
    CHECK(c->mode==MENU && !unit.package_size);
    attach();complete_transfer(next);remove_cable();
    press(DOWN);
    battery=2;press(SHUTTER);
    CHECK(!mutations && c->mode==MENU && c->notice==LOW_BATTERY);
    battery=3;step(0);
}
int main(int argc,char **argv) {
    setup();
    if(argc==2 && !strcmp(argv[1],"--bridge")) { attach();bridge(); }
    else { failure_cases();attach();complete_transfer(next); }
    remove_cable();
    CHECK(unit.camera.mode==REVIEW_UPDATE && !unit.camera.choice && unit.package_size==SIZE);
    press(DOWN);
    CHECK(!mutations);
    press(SHUTTER);
    CHECK(unit.camera.mode==RESTART_REQUIRED && mutations && !violation);
    CHECK(!unit.package_size);
    Choice trial;
    CHECK(boot_choose(&loader,true,&trial)==FW_OK && trial.trial && trial.bank==1);
    CHECK(boot_load(&loader,&trial,ram,sizeof ram)==FW_OK && !memcmp(ram,next+256,SIZE-256));
    CHECK(boot_confirm(&loader,&trial,complete)==FW_OK);
    CHECK(boot_choose(&loader,true,&trial)==FW_OK && !trial.trial && trial.bank==1 && !violation);
    CHECK(f_stat("HMNEXT.SYS",NULL)==FR_NO_FILE);
    storage_lost(&unit.media);
    CHECK(!fclose(card.disk));
    if(argc==1) puts("PASS  USB to RAM, all detach points, cancel, wrong hardware, tampering, expiry, low battery, physical approval and restart");
}
