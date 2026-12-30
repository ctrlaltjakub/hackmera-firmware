/*
 * One tethered shot. Leave actual charging, host negotiation and disk transfers
 * to the camera. Defer only the cable detection used to enter USB mode. The
 * camera owns the card until the capture task has closed all files. Never ask
 * the host and the camera to write to the same mounted volume.
 */
#include "mods.h"

volatile int usb_shot;
static volatile u32 started, closed;
enum { IDLE, ARMED, FLUSH };
#define DC_IN ((int (*)(void))0x6d5c)
int usb_waiting(void){return usb_shot==ARMED;}
void usb_arm(int requested){
    if(usb_shot==FLUSH || busy)return;
    if(requested && raw_probe_hooked() && SCREEN==0x102 && !CARD_OUT && !DC_IN()){
        started=NOW();
        usb_shot=ARMED;
    }else usb_shot=IDLE;
}
void usb_saved(void){
    if(usb_shot==ARMED){
        closed=NOW();
        usb_shot=FLUSH;
    }
}
int usb_detect(void){
    int dc=DC_IN();
#ifdef HM_REMOTE_BENCH
    remote_cable(dc);
#endif
    link_service(dc);
    if(usb_shot==IDLE)return dc;
    if(busy)return 0;
    u32 t=NOW();
    if(usb_shot==ARMED && SCREEN==0x102 && !CARD_OUT && t-started<9000u)return 0;
    if(usb_shot==FLUSH && t-closed<50u)return 0;
    usb_shot=IDLE;
    return dc;
}
