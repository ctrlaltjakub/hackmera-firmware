#include "gp_panel.h"

static u16 source[LCD_W*LCD_H];
u32 exercise_arm(u32 id,u32 rotation,u16 *reference,u32 exclusive) {
    if(rotation==0xffffffffu) return gp_panel_read_id(exclusive);
    if(rotation==0xfffffffeu) {
        GpPanel p={id,CCW,exclusive};
        return gp_panel_wake(p,reference!=NULL) && gp_panel_show(p);
    }
    for(unsigned i=0;i<LCD_W*LCD_H;i++) source[i]=i+1;
    Rotation actual=panel_pattern(reference);
    if(actual!=rotation) return 99;
    return gp_present((GpPanel){id,actual,exclusive},source);
}
