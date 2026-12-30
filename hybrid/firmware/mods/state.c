#include "mods.h"

#ifdef HM_REMOTE_BENCH
Config *remote_settings;
#else
Config config;
#endif
Extra grades[16];
State state;
volatile int active,busy,notice;
static u16 initial[5];
static const u8 offsets[5]={6,8,14,4,12};
u32 hash32(const void *start,u32 n) {
    u32 h=2166136261u;
    const u8 *p=start;
    while(n--)h=(h^*p++)*16777619u;
    return h;
}
int hm_read(const char*path,void*buf,int n) {
    int fd=fw_open(path,O_RDONLY);
    if(fd<0)return 0;
    u8 extra;
    int ok=fw_read(fd,buf,n)==n && fw_read(fd,&extra,1)==0;
    fw_close(fd);
    return ok;
}
int hm_config(void) {
    int fd=fw_open("C:\\HACKMERA.DAT",O_RDONLY);
    if(fd<0)return 0;
    int ok=fw_read(fd,&config,sizeof(config))==sizeof(config);
    u32 h=hash32(&config.count,sizeof(config)-8);
    if(ok && config.version==0x32464d48){
        ok=fw_read(fd,grades,sizeof(grades))==sizeof(grades);
        const u8 *p=(const u8*)grades;
        for(u32 i=0;i<sizeof(grades);i++)h=(h^p[i])*16777619u;
    }else if(config.version!=0x31464d48)ok=0;
    u8 extra;
    ok=ok && fw_read(fd,&extra,1)==0;
    fw_close(fd);
    if(!ok || config.hash!=h || config.count>16 || config.start>2 || config.flash>2 ||
       !(config.mask&1) || (config.reserved[3] && config.reserved[3]!=(FW_ID_WORD==0xda8e5?8:12)))return 0;
    for(int i=0;i<config.count;i++){
        Film *f=&config.list[i];
        if(!(f->id>>31) || f->name[19] || f->look.size<1 || f->look.size>4) return 0;
    }
    return 1;
}
static const char paths[2][16]={"C:\\HMST0.DAT","C:\\HMST1.DAT"};
/* The stock photo task flushes drive C before our files exist. A close can
   leave the directory entry in the FAT cache. Repeat the verified drive
   operation once after the last close, before allowing a USB handoff. */
static int commit_if(int present){
    if(present && RAM32(0x1d2d4)==0xe3a00002 &&
       RAM32(0x1d2d8)==branch(0x1d2d8,FW_CARD_SYNC) && RAM32(FW_CARD_SYNC)==0xe92d4010){
        ((void(*)(int))FW_CARD_SYNC)(2);
        return 1;
    }
    return 0;
}
void hm_commit(void){commit_if(!CARD_OUT);}
#ifdef HM_REMOTE_CANDIDATE
/* During mount, CARD_OUT still describes the previous UI state. */
int hm_stage_commit(int boot){
    return commit_if(boot ? hm_mounted() : !CARD_OUT);
}
#endif
#ifdef HM_REMOTE_CANDIDATE
volatile int saving_state;
static void store_card(void) {
#else
void hm_store(void) {
#endif
    if(CARD_OUT){notice=90;return;}
    boot_report();
    /* Keep alternating between valid generations. On a failed write the
       next attempt must target the same side, not the last good copy. */
    u32 prior=state.seq;
    ++state.seq;
    state.hash=hash32(&state.config_hash,sizeof(state)-8);
#ifdef HM_REMOTE_CANDIDATE
    int fd=fw_slot(paths[state.seq&1],sizeof(state),0);
#else
    int fd=fw_open(paths[state.seq&1],O_CREATE_TRUNC_RW);
#endif
    if(fd<0){state.seq=prior;notice=90;return;}
    int ok=fw_write(fd,&state,sizeof(state))==sizeof(state);
    fw_delay(3);
    if(fw_close(fd)||!ok){state.seq=prior;notice=90;}
    hm_commit();
}
#ifdef HM_REMOTE_CANDIDATE
/* The next frame can already show a different value while the UI task
   is still waiting for the first settings write. Do not queue taps then. */
void hm_store(void) {
    saving_state=1;
    store_card();
    saving_state=0;
}
#endif
void hm_sound(void) {
    for(int i=0;i<5;i++){
        volatile u16 *p=(volatile u16 *)(FW_SOUND_TABLE+offsets[i]);
        *p=state.sounds&(1<<i)?initial[i]:65535;
    }
}
void hm_load(void) {
    state=(State){.header=0x31534d48,.config_hash=config.hash,.raw=config.raw,.start=config.start,
       .flash=config.flash,.remember=config.remember,.sounds=config.sounds,.detail=config.reserved[1]==1,
       .stamp=config.reserved[7]<=4?config.reserved[7]:0};
    for(int i=0;i<4;i++)state.id|=(u32)config.reserved[8+i]<<(8*i);
    for(int i=0;i<2;i++){
        State tmp;
        if(hm_read(paths[i],&tmp,sizeof(tmp)) && tmp.header==state.header &&
           tmp.config_hash==config.hash && tmp.hash==hash32(&tmp.config_hash,sizeof(tmp)-8) &&
           tmp.start<3 && tmp.flash<3 && tmp.video<3 && tmp.detail<2 && tmp.stamp<=4 && tmp.seq>state.seq)state=tmp;
    }
    /* Use the same RAM switch as the built-in date page and calendar icon.
       Do not commit any settings to internal flash at startup. */
    if(state.stamp>=2)DATE_ENABLED=state.stamp!=2;
    if(FW_ID_WORD!=0xda8e5)state.raw=state.detail=0;
    active=0;
    if(state.remember){
        if(state.id<12 && (config.mask&(1<<state.id)))active=state.id;
        for(int i=0;i<config.count;i++)if(config.list[i].id==state.id)active=i+12;
    }
    for(int i=0;i<5;i++)initial[i]=*(volatile u16 *)(FW_SOUND_TABLE+offsets[i]);
    hm_sound();
    if(state.start)RAM32(FW_NEXT_STATE_LITERAL)=state.start==1?0x102:0x101;
}
