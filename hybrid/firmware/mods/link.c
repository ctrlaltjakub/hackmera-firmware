/* v008 USB disk mode. The normal block driver keeps sole ownership.
   A status read and two clock commands. No disk, sensor, clock setting or
   task services are called from the control endpoint interrupt. */
#include "mods.h"

#define REGISTER ((void(*)(void(*)(void)))0x2ae8c)
#define DESCRIPTOR ((void(*)(unsigned,const u8*))0x2aeec)
#define USB_START ((int(*)(u32))0x89eac)
#define TRANSMIT ((int(*)(const u8*,unsigned))0x888e0)
#define BEFORE (0xeb000000u|((0x89eac-0x6738)/4))
#define REPLY_HANDLER RAM32(0x119980)
#define CONTEXT ((volatile const u32 *)0x11a2c0)
#define REQUEST ((const volatile u8 *)0x11a2f0)
#define PANEL (*(volatile const u16*)0x107dfa)
#define TICKS RAM32(0x1a2178)

static u32 status[16];
enum { OFF, READY, PROPOSED, QUEUED, FAILED };
static volatile u32 phase, proposal, ticket, since, service;
#define VOLUME_ACTIVE (RAM32(0x11fb28)==1)
#define LAST_SECOND 2366755199u /* Local calendar, 2025 through 2099. */

/* When externally powered Kodak can freeze the display level and even
   increase the cached bars on falling voltage. Watch the ADC mailbox
   read by the native sampler. Never configure a peripheral or replace
   its interrupt. The sampler's ring can advance on a stale conversion.
   Require four recent, changing, channel-1 values. If an absolutely
   stable signal cannot be distinguished from a stall, omit the icon. */
#define ADC_MAILBOX (*(const volatile u16*)0x10cd4a)
enum { GAP=200, INTERVAL=16, UNKNOWN=255 };
static u16 readings[4];
static unsigned used, last_raw;
static u32 sampled[4];
static volatile u32 oldest, level;
static void reset_power(void){
    level=UNKNOWN;
    used=0;
    last_raw=0;
}
static void power_service(int connected){
    u32 now=TICKS;
    if(!connected || !VOLUME_ACTIVE || *(const volatile u8*)0x10cd2c){
        reset_power();
        return;
    }
    if(used && now-sampled[0]>=GAP)reset_power();
    u16 sample=ADC_MAILBOX;
    unsigned raw=sample>>4;
    if((sample&7)!=1 || !raw || raw==4095){reset_power();return;}
    if(used && (raw>last_raw+128 || last_raw>raw+128))reset_power();
    if(used && (last_raw==raw || now-sampled[0]<INTERVAL))return;
    last_raw=raw;
    if(used<4)used++;
    unsigned sum=raw;
    for(unsigned i=used-1;i;i--){
        sampled[i]=sampled[i-1];
        readings[i]=readings[i-1];
        sum+=readings[i];
    }
    readings[0]=raw;
    sampled[0]=now;
    /* Use the native thresholds. A falling reading caps the estimate. */
    if(raw*4<sum)sum=raw*4;
    level=UNKNOWN;
    oldest=sampled[3];
    level=used==4?(sum>4*2600?3:sum>4*2420?2:sum>4*2190?1:0):UNKNOWN;
}

static void sample_clock(void){
    u32 t[7]={0};
    ((int(*)(u32*))0x7d4)(t);
    status[6]=t[5]|(t[4]<<16)|(t[3]<<24);
    status[7]=(status[7]&0xff000000)|t[2]|(t[1]<<8)|(t[0]<<16);
    status[10]=TICKS;
}

static int clock_supported(void){
    /* Native local-time setter, physical RTC readback and lock. The
       supported build uses Jan 1, 2025 and no separate time zone. */
    u32 guard=RAM32(0x11f7fc);
    return guard>=0x100000 && guard<0x800000 && !(guard&3) &&
        RAM32(0xff938)==2460677 && !*(volatile u8*)0x10b2ac && !RAM32(0x10b2b0) &&
        hash32((const u8*)0x7d4,0x1d8)==0x2ba8925e &&
        hash32((const u8*)0xa30,0x114)==0xb377f5d5 &&
        hash32((const u8*)0x2ef10,0x200)==0x4923baef &&
        hash32((const u8*)0x2e7c8,0x1bc)==0x8bda226c &&
        hash32((const u8*)0x2e750,0x78)==0xc6d2f3ce;
}

static int set_clock(u32 secs){
    static const u8 lengths[]={31,28,31,30,31,30,31,31,30,31,30,31};
    u32 n=secs/86400,year=2025,month=1;
    while(n>=365+!(year&3u)){n-=365+!(year&3u);year++;}
    for(;;month++){
        u32 length=lengths[month-1]+(month==2 && !(year&3u));
        if(n<length)break;
        n-=length;
    }
    typedef int (*SetDate)(u32,u32,u32,u32,u32,u32);
    if(((SetDate)0xa30)(secs%60,secs/60%60,secs/3600%24,n+1,month,year))return 0;
    /* The menu setter reports success even if the battery-backed
       counter did not change. Read that separately under its lock. */
    u32 raw[4]={0};
    ((void(*)(void))0x2e750)();
    int r=((int(*)(u32*))0x2e7c8)(raw);
    ((void(*)(void))0x2e76c)();
    if(r || raw[0]>=60 || raw[1]>=60 || raw[2]>=24 || raw[3]>27392)return 0;
    return raw[0]+60*(raw[1]+60*(raw[2]+24*raw[3]))-secs<=1;
}

/* Called by the camera's periodic cable task. Interrupts can only queue
   a single short-lived request. No reads or writes on the SD card. */
void link_service(int connected){
    if(status[0])power_service(connected);
    if(!phase)return;
    service=connected && VOLUME_ACTIVE?TICKS:0;
    if(phase!=QUEUED)return;
    u32 target=proposal;
    int ok=service && TICKS-since<150 && PANEL==0x9109 && target<=LAST_SECOND &&
        clock_supported() && set_clock(target);
    sample_clock();
    if(ok)status[13]=ticket;
    __asm__ volatile("":::"memory");
    phase=ok?READY:FAILED;
}

static void reply(void){
    if(REQUEST[0]!=0xc0 || REQUEST[6]!=64 || REQUEST[7] ||
       PANEL!=0x9109 || !status[4])return;
    u32 arg=REQUEST[2]|(REQUEST[3]<<8)|(REQUEST[4]<<16)|((u32)REQUEST[5]<<24);
    u32 op=REQUEST[1],now=TICKS;
    int available=phase && service && now-service<50 && VOLUME_ACTIVE;
    if(phase==PROPOSED && now-since>=150)phase=READY;
    const u32 *out=status;
    if(op==0x4b){
#ifdef HM_REMOTE_CANDIDATE
#ifdef HM_MIRROR_LAB
        if(arg==0x484d0003 && VOLUME_ACTIVE){
            extern volatile u32 mirrors[16];
            mirrors[0]=0x314d4648; /* HFM1. No media access from USB. */
            mirrors[1]=status[4];
            mirrors[2]=HM_RELEASE;
            mirrors[15]=hash32((const u32*)mirrors,60);
            out=(const u32*)mirrors;
            goto emit;
        }
#endif
        if(arg==0x484d0002){
            extern volatile u32 probes[16];
            probes[0]=0x32525048; /* HPR2, fixed connection counters only */
            probes[15]=hash32((const u32*)probes,60);
            out=(const u32*)probes;
            goto emit;
        }
#endif
        if(arg!=0x484d0001)return;
    }else if(op==0x4c){
        if(!available || phase==QUEUED || arg>LAST_SECOND)return;
        proposal=arg;
        since=now;
        phase=PROPOSED;
    }else if(op==0x4d){
        if(!available || phase!=PROPOSED || !arg || arg==status[13] || arg!=ticket)return;
        phase=QUEUED;
    }else return;
    status[5]=now;
    u32 bars=now-oldest<GAP && VOLUME_ACTIVE?level:UNKNOWN;
    status[7]=(status[7]&0x00ffffff)|(bars<<24);
    status[12]=available?phase:OFF;
    status[14]=phase==PROPOSED && available?proposal:0;
    status[15]=hash32(status,60);
    if(op==0x4c)ticket=status[15]; /* Echo the exact proposal, including this connection and tick. */
#ifdef HM_REMOTE_CANDIDATE
emit:
#endif
    RAM32(0x11a2ec)=0;
    TRANSMIT((const u8*)out,64);
}
static int start(u32 arg){
    static const u8 name[28] __attribute__((aligned(4)))={
        28,3,'H',0,'a',0,'c',0,'k',0,'m',0,'e',0,'r',0,'a',0,' ',0,'L',0,'i',0,'n',0,'k',0};
    RAM32(0x6730)=BEFORE;
    if(arg==0xe00a8 && !REPLY_HANDLER && CONTEXT[0]==0xffd14 &&
       CONTEXT[1]==0xffd28 && CONTEXT[6]==0xf3746 && PANEL==0x9109 && status[4]){
        /* Use the same calendar as the native photo imprint. The phone
           receives the time at connection plus elapsed 100 Hz ticks. */
        phase=clock_supported()?READY:OFF;
        status[0]=0x314b4c48; /* HLK1 */
        status[1]=0x140a0000|PANEL;
        status[2]=HM_RELEASE;
        status[3]=config.hash;
        reset_power();
        status[7]=0xff000000u;
        sample_clock();
        status[8]=state.seq;
        status[9]=state.id;
        status[11]=stamp_mode();
        DESCRIPTOR(9,name);
        REGISTER(reply);
    }
    return USB_START(arg);
}
void link_prepare(void){
    if(PANEL!=0x9109 || RAM32(0x6730)!=BEFORE || RAM32(0x7344)!=0xffa10 ||
       hash32((const u8*)0x2ae8c,12)!=0x164b5518 ||
       hash32((const u8*)0x2aeec,132)!=0x5b39df7d ||
       hash32((const u8*)0x2aa74,528)!=0xd15fd38c ||
       hash32((const u8*)0x2acdc,48)!=0xb1cafa9c ||
       hash32((const u8*)0x6670,204)!=0xccb62cf8 ||
       hash32((const u8*)0x888e0,200)!=0xa4fdf788 ||
       hash32((const u8*)0x89eac,44)!=0xd1b3f107)return;
    /* Correlate a live connection with a boot log. A correlation value
       alone can never authorize a firmware change. */
    u32 t[5]={TICKS,config.hash,state.seq,RAM32(0xc0040000),RAM32(0xc0040004)};
    status[4]=hash32(t,sizeof(t))|1;
    RAM32(0x6730)=branch(0x6730,(u32)start);
    log_printf("Link %08x.\r\n",status[4]);
}
