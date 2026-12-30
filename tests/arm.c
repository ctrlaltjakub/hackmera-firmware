#include "camera.h"

/* Identical test sequence compiled for the host and the ARM instruction set.
 * Do not interpret simulator RAM layout as a boot header or board mapping. */
static Camera camera;
static u16 screen[LCD_W*LCD_H];
static int16_t pcm[3000];
u32 exercise_arm(const u8 *config) {
    static const Button sequence[]={PLAY,DOWN,DOWN,UP,POWER,DOWN,DOWN,PLAY,
        SHUTTER,SHUTTER,DOWN,SHUTTER,DOWN,DOWN,PLAY,UP,PLAY,UP,PLAY,PLAY,PLAY};
    Camera *c=&camera;
    camera_init(c);
    if(!settings_import(&c->settings,config,CFG_V2)) return 0;
    c->settings.prefs.start=0;
    c->sensor_ready=c->card=true;
    c->now=(Clock){2028,2,29,21,30,0};
    c->battery=2;
    camera_on(c,0);
    draw(c,screen,0);
    u32 result=fingerprint((u8 *)screen,sizeof screen);
    camera_tick(c,690);
    for(u32 i=0;i<sizeof sequence/sizeof *sequence;i++) {
        camera_key(c,sequence[i],false,720+i*100);
        draw(c,screen,0);
        result=(result*33)^fingerprint((u8 *)screen,sizeof screen);
    }
    for(int i=0;i<5;i++) {
        int n=sfx(i,0,pcm,3000);
        result=(result*33)^fingerprint((u8 *)pcm,2*n);
    }
    return result;
}
#ifdef HOST_TEST
#include <stdio.h>
int main(void) {
    u8 file[CFG_V2];
    if(fread(file,1,sizeof file,stdin)!=sizeof file) return 1;
    printf("%08x\n",exercise_arm(file));
    return 0;
}
#endif
