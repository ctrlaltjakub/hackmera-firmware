#include "block_image.h"
#include "runtime.h"
#include <string.h>
enum { ROOM=256*1024 };
static Runtime unit;
static Camera *c=&unit.camera;
static u8 slots[2][ROOM],preview[PREVIEW_SIZE];
static u32 elapsed,seconds,drawn,out,exposures,writes,simulate_loss;
static bool flash,connected,rolling,off;
static int version=8;
static bool get(void *ctx,unsigned id,unsigned offset,void *dst,u32 count) {
    (void)ctx;
    assert(id<2 && offset<ROOM && count<=ROOM-offset);
    bytes(dst,slots[id]+offset,count);
    return true;
}
static bool put(void *ctx,unsigned id,unsigned offset,const void *src,u32 count) {
    (void)ctx;
    assert(id<2 && offset<ROOM && count<=ROOM-offset && count<=256);
    if(++writes==simulate_loss) return false;
    for(unsigned i=0;i<count;i++) assert(slots[id][offset+i]==255);
    bytes(slots[id]+offset,src,count);
    return true;
}
static bool erase(void *ctx,unsigned id) {
    (void)ctx;
    assert(id<2);
    memset(slots[id],255,ROOM);
    return true;
}
static bool sample(void *ctx,u32 *value) { (void)ctx;*value=seconds;return true; }
static bool adjust(void *ctx,u32 value) { (void)ctx;seconds=value;return true; }
static u32 draw_cost;
static u32 millis(void *ctx) { (void)ctx;elapsed+=draw_cost;return elapsed; }
static int sensor(void *ctx,unsigned address,unsigned width,unsigned reg) {
    (void)ctx;
    if(address==SP_ADDR && (version==8 || !version) && width==8)
        return reg==0xfd?0:reg==2?0x14:0x0a;
    if(address==OV_ADDR && (version==12 || !version) && width==16)
        return reg==0x300a?0x97:0x32;
    return -1;
}
static bool start(void *ctx,SensorKind kind) {
    (void)ctx;
    return (version==8 && kind==SUPERPIX_140A) || (version==12 && kind==OMNIVISION_9732);
}
static const u8 *expose(void *ctx,bool fire,u8 *raw) {
    (void)ctx;
    exposures++;
    flash=fire;
    for(unsigned i=0;i<SENSOR_BYTES;i++) raw[i]=i/1296+exposures;
    return raw;
}
static bool video(void *ctx,bool active) { (void)ctx;rolling=active;return true; }
static void display(void *ctx,const u16 *pixels) {
    (void)ctx;
    drawn++;
    out=fingerprint((const u8*)pixels,LCD_W*LCD_H*2);
}
static void shutdown(void *ctx) { (void)ctx;off=true; }
static bool usb(void *ctx,Usb *endpoint) { (void)ctx;connected=endpoint!=NULL;return true; }
static Board b={
    .sensor={.get=sensor},.start=start,.expose=expose,.video=video,.milliseconds=millis,
    .display=display,.power_down=shutdown,.usb=usb,.pocket={NULL,ROOM,get,put,erase},
    .drive={0xffff,0xfffe,100,10,true},.webcam={0xffff,0xfffd,100,10,true},
    .rtc={NULL,sample,adjust,2025},.info={.major=1,.confirmed_boot=true,.board=1}
};
static void step(unsigned n,unsigned mask) {
    elapsed+=n;
    runtime_step(&unit,mask,3);
}
static void press(unsigned k,bool held) {
    step(30,1u<<k);
    step(30,1u<<k);
    if(held) step(2200,1u<<k);
    step(30,0);
    step(30,0);
}
static void key(unsigned k) { press(k,false); }
static void delete(bool all) {
    press(PLAY,true);
    assert(c->mode==DELETE_MENU);
    if(all) key(DOWN);
    key(SHUTTER);
    assert(c->mode==CONFIRM);
    key(DOWN);key(SHUTTER);
    step(40,0);
    assert(c->mode==PLAYBACK);
}
static void viewfinder(void) {
    assert(c->mode==PHOTO);
    LiveFrame live={unit.raw,SENSOR_BYTES,0xfffffffeu,{41667,800,4,8,128,50},{792,128},true};
    ReadingPlan decision;
    assert(!unit.have_frame && !unit.meter.use_flash && unit.sampling==NORMAL_VIEW);
    memset(unit.raw,0,sizeof unit.raw);
    assert(runtime_raw(&unit,live,&decision) && !decision.dark);
    assert(!runtime_raw(&unit,live,&decision) && !decision.change);
    live.serial--;
    assert(!runtime_raw(&unit,live,&decision));
    live.serial+=2;
    draw_cost=77;
    assert(runtime_raw(&unit,live,&decision) && !decision.dark);
    assert(unit.sampling==QUICK_VIEW);
    live.serial++;
    live.settled=false;
    assert(runtime_raw(&unit,live,&decision) && !decision.dark && !decision.change);
    live.serial++;
    live.settled=true;
    draw_cost=12;
    assert(runtime_raw(&unit,live,&decision) && decision.dark && unit.dim);
    for(int k=0;k<11;k++) { live.serial++;assert(runtime_raw(&unit,live,&decision)); }
    assert(unit.sampling==NORMAL_VIEW);
    draw_cost=0;
}
static void photo(void) {
    assert(c->mode==PHOTO);
    if(!unit.have_frame) viewfinder();
    assert(unit.meter.use_flash && unit.dim);
    memset(preview,128,sizeof preview);
    assert(runtime_preview(&unit,preview,true));
    unsigned before=exposures;
    key(SHUTTER);
    assert(c->mode==PHOTO && c->notice==OK && exposures==before+1 && flash);
}
static void internal(void) {
    assert(erase(NULL,0) && erase(NULL,1));
    version=12;
    assert(runtime_start(&unit,b,NULL,3));
    assert(unit.kind==OMNIVISION_9732);
    step(770,0);key(PLAY);
    photo();photo();
    assert(exposures==2 && unit.encoded<=ROOM-POCKET_HEADER && writes<=2*(ROOM/256+1));
    assert(c->media_count==2);
    key(SHUTTER);
    assert(c->notice==NO_SPACE);
    key(PLAY);
    assert(c->mode==PLAYBACK && unit.view_ok);
    delete(false);
    assert(c->media_count==1 && unit.view_ok);
    assert(runtime_start(&unit,b,NULL,3));
    step(770,0);
    assert(c->media_count==1);
    key(PLAY);key(PLAY);delete(true);
    assert(c->media_count==0 && unit.pocket.empty==3);
    runtime_attach(&unit,true,true);
    assert(c->mode==USB_WEBCAM && connected && unit.usb.webcam);
    runtime_attach(&unit,false,true);
    assert(!connected && c->mode==MENU);
    const u8 image[]={0xff,0xd8,1,2,3,4,0xff,0xd9};
    simulate_loss=writes+2;
    assert(!pocket_add(&unit.pocket,image,sizeof image));
    assert(pocket_scan(&unit.pocket,b.pocket) && !unit.pocket.count && unit.pocket.empty==2);
    slots[1][109]=42;
    assert(!pocket_add(&unit.pocket,image,sizeof image));
    assert(slots[1][109]==42);
    version=0;
    assert(!runtime_start(&unit,b,NULL,3));
    step(770,0);
    assert(c->mode==MENU && !c->sensor_ready);
    key(PLAY);assert(c->mode==MENU && c->notice==BAD_SENSOR);
}
static int16_t pcm[3200];
int main(void) {
    internal();
    TestCard disk;
    Volume media;
    Blocks card=make_image(&disk,"build/system.img",262144);
    assert(storage_begin(&media,card,(Clock){2026,1,1,0,0,0}) && storage_format(&media,true));
    storage_lost(&media);
    version=8;
    assert(runtime_start(&unit,b,&card,3));
    assert(c->mode==SPLASH && c->card && unit.kind==SUPERPIX_140A && out);
    step(30,0);
    assert(runtime_audio_out(&unit,pcm,3200)==2700);
    step(700,0);
    assert(c->mode==MENU);
    key(UP);key(PLAY);
    assert(c->mode==OPTIONS);
    key(SHUTTER);key(SHUTTER);
    assert(c->settings.prefs.photo_stamp==STAMP_TIME);
    key(DOWN);key(SHUTTER);
    assert(c->settings.prefs.video_stamp);
    key(DOWN);key(DOWN);key(SHUTTER);
    assert(c->mode==SET_CLOCK && c->edit.year==2025);
    key(DOWN);
    assert(c->edit.year==2099);
    key(UP);
    assert(c->edit.year==2025);
    key(UP);for(int i=0;i<5;i++) key(SHUTTER);
    assert(c->mode==OPTIONS && c->now.year==2026 && seconds==31536000);
    key(DOWN);key(DOWN);key(SHUTTER);
    assert(c->settings.prefs.raw);
    key(POWER);key(DOWN);key(SHUTTER);
    assert(c->mode==PHOTO);
    for(int i=0;i<12;i++) {
        memset(preview,126,sizeof preview);
        assert(runtime_preview(&unit,preview,false));
        key(UP);
    }
    photo();
    assert(c->media_count==1 && f_stat("RAW/PICT0000.DNG",NULL)==FR_OK);
    key(PLAY);
    assert(unit.view_ok && !c->video_file);
    delete(false);
    assert(!c->media_count && f_stat("RAW/PICT0000.DNG",NULL)==FR_NO_FILE);
    key(POWER);photo();
    key(POWER);key(DOWN);key(PLAY);key(SHUTTER);
    assert(rolling && c->mode==RECORDING);
    memset(unit.gp,128,FRAME_SPACE);
    for(int i=0;i<5;i++) {
        assert(runtime_video(&unit,unit.gp,960,720));
        assert(runtime_audio_in(&unit,pcm,3200));
        step(200,0);
    }
    runtime_attach(&unit,true,true);
    assert(c->mode==FINISHING && !connected);
    step(1,0);
    assert(unit.recorder.movie.frames==30 && unit.recorder.movie.samples==16000);
    assert(!rolling && connected && c->mode==USB_CARD && unit.published);
    assert(!storage_local(&unit.media) && !unit.media.open_files);
    assert(unit.usb.info.sensor==SP_ID);
    runtime_attach(&unit,false,true);
    assert(!connected && storage_writable(&unit.media) && c->mode==MENU);
    assert(c->media_count==2 && c->settings.prefs.raw && c->settings.prefs.photo_stamp==STAMP_TIME);
    key(PLAY);key(PLAY);
    assert(c->mode==PLAYBACK && c->video_file && unit.view_ok);
    key(SHUTTER);step(40,0);
    assert(c->mode==MOVIE && runtime_audio_out(&unit,pcm,1600)>0);
    key(SHUTTER);assert(c->mode==PAUSED);
    assert(!runtime_audio_out(&unit,pcm,1600));
    key(SHUTTER);assert(c->mode==MOVIE);
    for(int i=0;i<32;i++) step(40,0);
    assert(c->mode==PLAYBACK && !unit.media.open_files);
    delete(false);
    assert(c->media_count==1 && !c->video_file && unit.view_ok);
    key(POWER);press(POWER,true);step(600,0);
    assert(off && c->mode==ASLEEP && drawn>50);
    storage_lost(&unit.media);
    /* A damaged mirror must stay readable. The USB status and control UI
     * need to agree even if the last on-card receipt says writable. */
    u8 sector[512],before[512];
    assert(image_read(&disk,0,sector,1));
    u32 start=read32(sector+454);
    assert(start && image_read(&disk,start,sector,1) && read16(sector+22)>4);
    u32 target=start+read16(sector+14)+read16(sector+22)+3;
    assert(image_read(&disk,target,before,1));
    bytes(sector,before,512);
    sector[32]^=1;
    assert(image_write(&disk,target,sector,1));
    int n=disk.writes;
    assert(runtime_start(&unit,b,&card,3));
    step(650,0);
    assert(c->mode==MENU && c->card && c->media_count==1 && c->notice==CHECK_CARD);
    key(SHUTTER);
    unsigned taken=exposures;
    key(SHUTTER);
    assert(exposures==taken && c->notice==CHECK_CARD && c->media_count==1);
    key(PLAY);
    assert(c->mode==PLAYBACK && unit.view_ok);
    runtime_attach(&unit,true,true);
    assert(c->mode==USB_CARD && connected && !unit.published);
    u8 config[8]={0,9,1,0,0,0,0,0};
    assert(usb_control(&unit.usb,config,NULL,0,NULL,0)==0);
    u8 request[8]={0xc0,0x48,1,0,0,0,64,0};
    assert(usb_control(&unit.usb,request,NULL,0,sector,64)==64 && (sector[11]&64));
    runtime_attach(&unit,false,true);
    assert(c->card && c->media_count==1 && c->notice==CHECK_CARD && disk.writes==n);
    storage_lost(&unit.media);
    assert(image_write(&disk,target,before,1));
    assert(!fclose(disk.disk));
    puts("PASS  Read-only warning survives startup, gallery and USB available, no writes on map disagreement");
    printf("PASS  Camera session, %u LCD refreshes, settings, clock, flash, paired photo, movie, USB, playback, delete, two internal photos and power off (%zu bytes)\n",drawn,sizeof unit);
}
