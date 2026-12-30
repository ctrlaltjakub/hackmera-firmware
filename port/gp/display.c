#include "gp_panel.h"

enum { DATA=1u<<4, RESET=1u<<3, SELECT=1u<<10 };
typedef volatile u32 *Bank;
static Bank const group1=(Bank)(uintptr_t)0xc0000020;
static Bank const group3=(Bank)(uintptr_t)0xc0000060;
static Bank const serial=(Bank)(uintptr_t)0xc0090000;
enum { OUTPUT=1, DIRECTION=2 };
enum { TRANSMIT=2, RX_STATUS=3, RECEIVE=4 };

static int first(Rotation rotation) {
    return (rotation==CW || rotation==REVERSE_TRANSPOSE?(LCD_H-1)*LCD_W:0)
        +(rotation==CCW || rotation==REVERSE_TRANSPOSE?LCD_W-1:0);
}
static int across(Rotation rotation) {
    return rotation==CW || rotation==REVERSE_TRANSPOSE?-LCD_W:LCD_W;
}
static int down(Rotation rotation) {
    return rotation==CCW || rotation==REVERSE_TRANSPOSE?-1:1;
}
/* Bench calibration. The input of the independent reference test is filled
 * with the 1-based position of every pixel. Require a full permutation. */
Rotation panel_pattern(const u16 converted[LCD_W*LCD_H]) {
    if(!converted) return PANEL_UNKNOWN;
    for(Rotation r=CW;r<=REVERSE_TRANSPOSE;r++) {
        unsigned n=0;
        for(int row=0;row<LCD_W;row++) {
            int k=first(r)+row*down(r);
            for(int col=0;col<LCD_H;col++,k+=across(r)) {
                if(converted[n]!=k+1) goto mismatch;
                n++;
            }
        }
        return r;
mismatch:;
    }
    return PANEL_UNKNOWN;
}

static void select_panel(bool data) {
    if(data) group1[OUTPUT]|=DATA;
    else group1[OUTPUT]&=~DATA;
    group3[OUTPUT]&=~SELECT;
}
static void release_panel(void) { group3[OUTPUT]|=SELECT; }
static bool send_byte(u8 byte) {
    serial[TRANSMIT]=byte;
    for(unsigned poll=0;poll<1024;poll++) {
        if(serial[RX_STATUS]&7u) {
            (void)serial[RECEIVE];
            return true;
        }
    }
    return false;
}
static bool command(u8 code) {
    select_panel(false);
    bool ok=send_byte(code);
    release_panel();
    return ok;
}
static bool range(u8 code,u8 first,u8 last) {
    if(!command(code)) return false;
    select_panel(true);
    bool ok=send_byte(0) && send_byte(first) && send_byte(0) && send_byte(last);
    release_panel();
    return ok;
}
/* Application of the standard display interface after the board has
 * powered and calibrated its panel. No analog settings, pin routing or
 * reset are guessed here. This operation precedes timer A and the UI. */
static bool configured(void) {
    return serial[0]==0x8001 && serial[5]==0x103 &&
           (group1[DIRECTION]&(DATA|RESET))==(DATA|RESET) &&
           (group1[OUTPUT]&RESET) && (group3[DIRECTION]&SELECT) &&
           (group3[OUTPUT]&SELECT) && !(serial[RX_STATUS]&7u);
}
static bool parameter(u8 code,u8 v) {
    if(!command(code)) return false;
    select_panel(true);
    bool ok=send_byte(v);
    release_panel();
    return ok;
}
static void restore_phase(bool data) {
    if(data) group1[OUTPUT]|=DATA;
    else group1[OUTPUT]&=~DATA;
}
static bool settle(void) {
    /* 120 ms spans a wrap at 562500 Hz. Sum short increments instead
     * of testing the 16-bit counter against an unreachable deadline. */
    volatile const u32 *const timer=(volatile const u32 *)(uintptr_t)0xc0020060;
    u16 last=timer[4];
    unsigned elapsed=0,stuck=0;
    for(unsigned i=0;i<2000000;i++) {
        if(timer[0]!=0xa061) return false;
        u16 next=timer[4],delta=(u16)(next-last);
        if(delta>1024) return false;
        if(delta) stuck=0;
        else if(++stuck==2048) return false;
        elapsed+=delta;
        if(elapsed>=67500) return true;
        last=next;
    }
    return false;
}
bool gp_panel_wake(GpPanel p,bool calibrated) {
    if(!calibrated || !p.exclusive || p.id!=0x9109 || p.rotation!=CCW ||
       !configured() || !settle() || !configured()) return false;
    bool data=group1[OUTPUT]&DATA;
    bool ok=parameter(0x3a,5) && parameter(0x36,0xd8) && command(0x11);
    restore_phase(data);
    return ok && settle() && configured();
}
bool gp_panel_show(GpPanel p) {
    if(!p.exclusive || p.id!=0x9109 || p.rotation!=CCW || !configured()) return false;
    bool data=group1[OUTPUT]&DATA;
    bool ok=command(0x29);
    restore_phase(data);
    return ok;
}
DisplayResult gp_present(GpPanel p,const u16 pixels[LCD_W*LCD_H]) {
    if(!p.exclusive || !pixels || p.id!=0x9109 || p.rotation<CW || p.rotation>REVERSE_TRANSPOSE)
        return PROFILE_UNKNOWN;
    if((group1[DIRECTION]&(DATA|RESET))!=(DATA|RESET) || !(group1[OUTPUT]&RESET) ||
       !(group3[DIRECTION]&SELECT) || !(group3[OUTPUT]&SELECT)) return PINS_BUSY;
    if(serial[RX_STATUS]&7u) return BUS_BUSY;
    bool last_data=group1[OUTPUT]&DATA;
    bool ok=range(0x2a,24,24+LCD_H-1) && range(0x2b,0,LCD_W-1) && command(0x2c);
    if(ok) {
        const int start=first(p.rotation),step=across(p.rotation),next=down(p.rotation);
        select_panel(true);
        for(int y=0;y<LCD_W && ok;y++) {
            int i=start+y*next;
            for(int x=0;x<LCD_H;x++,i+=step) {
                u16 rgb=pixels[i];
                if(!send_byte(rgb>>8) || !send_byte(rgb)) { ok=false;break; }
            }
        }
        release_panel();
    }
    restore_phase(last_data);
    return ok?DISPLAY_OK:NO_RESPONSE;
}
