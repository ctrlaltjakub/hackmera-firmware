#include "mods.h"
/* The startup preference and the first visible mode can disagree. Record
   the order of the mount, transition and first button event for this build.
   No file access from the queue callback or the input scanner. */
#define POST ((int(*)(u32,u32))0x8f308)
static volatile u32 mount_screen,requested,first_mode,first_input;
static int reported;
#define HOME 0x10d
#define CURSOR (*(volatile u8 *)(RAM32(0x25058)+1))
#define START_CHOICE 0x70e3
static volatile int waiting;
static u32 mounted;

static int launch(u32 q,u32 screen){
    requested=screen;
    if(RAM32(0x61bc)==0xe3a00001 && (state.sounds&1))
        ((int(*)(int))0x1e850)(2);
    return POST(q,screen);
}
void hm_boot(void){
    mount_screen=SCREEN;
    /* The menu may already be visible by the time the SD task can load
       us. Only the initial mount can request a delayed transition. */
    mounted=NOW();
    waiting=mount_screen==HOME && state.start && mounted<500 && CURSOR==1;
    patch32(0x6388,0xeb0223de,branch(0x6388,(u32)launch));
}
/* This is the menu's native card-status callback. It may be the first
   notification after the menu was already blocked in the stock queue
   reader. Let the original handler finish before choosing a mode. */
void boot_card(u32 drive){
    ((void(*)(u32))0x220d8)(drive);
    if(waiting!=1)return;
    waiting=0;
    if(drive!=2 || SCREEN!=HOME || CURSOR!=1 || NOW()-mounted>=300)return;
    waiting=2;
    ((int(*)(u32,u32,u32,u32,u32))0x25990)(RAM32(RAM32(0x735c)),START_CHOICE,0,0,0);
}

int boot_choice(u32 *msg,int screen){
    u32 k=*msg;
    if(k==START_CHOICE){
        int pending=waiting;
        waiting=0;
        if(pending!=2 || screen!=HOME || CURSOR!=1 || CARD_OUT || NOW()-mounted>=300 ||
           ((int(*)(void))0x6d5c)())return 1;
        /* Use the normal guarded menu action. A queued raw shutter code
           could shoot a picture if a real button won the race. */
        CURSOR=state.start;
        requested=state.start==1?0x102:0x101;
        *msg=0x7001;
        return 0;
    }
    if(screen!=HOME || k==0x5014 || (k>=0x7000 && k<=0x700a) ||
       (k>=0x7060 && k<=0x7066) || k==0x70e1)waiting=0;
    return -1;
}

void boot_input(u32 message,int screen){
    if(!first_mode && (screen==0x101 || screen==0x102 || screen==0x10d))first_mode=screen;
    if(!first_input && (message&0xff00)==0x7000)first_input=((u32)screen<<16)|message;
}
void boot_report(void){
    if(reported || !first_input)return;
    reported=1;
    log_printf("Mount %d. Requested %d. First mode %d. Input %08x.\r\n",
               mount_screen,requested,first_mode,first_input);
#ifdef HM_REMOTE_CANDIDATE
    log_flush(LOG_FOLLOW_UP);
#else
    log_flush();
#endif
}
