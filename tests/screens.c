#include "pixels.h"
#include <stdio.h>
#include <assert.h>

static u16 lcd[LCD_W*LCD_H],view[VIEW_W*LCD_H];
static void shot(Camera *c,const char *name) {
    draw(c,lcd,view);
    char path[128];
    snprintf(path,sizeof path,"build/%s.ppm",name);
    FILE *f=fopen(path,"wb");
    assert(f);
    fprintf(f,"P6\n160 80\n255\n");
    for(unsigned i=0;i<sizeof lcd/sizeof *lcd;i++) {
        unsigned p=lcd[i];
        fputc((p>>11)*255/31,f);
        fputc(((p>>5)&63)*255/63,f);
        fputc((p&31)*255/31,f);
    }
    fclose(f);
}
int main(void) {
    Camera c;
    camera_init(&c);
    c.sensor_ready=c.card=true;
    c.battery=3;
    c.now=(Clock){2026,12,28,21,30,0};
    for(int y=0;y<LCD_H;y++) for(int x=0;x<VIEW_W;x++) {
        int dx=x-72,dy=y-31;
        u16 pixel=y>=45?VIOLET:y>=36?TANGERINE:y>=27?BERRY:y>=18?LILAC:BLUE;
        if(dx*dx+dy*dy<130) pixel=SUN;
        if(y>=44 && y<56 && ((x+2*y)%13)<5) pixel=x>55 && x<86?SUN:LILAC;
        if(y>54+((x*5+21)%20)/3 || (x<40 && y>19+x) || (x>78 && y>126-x)) pixel=INK;
        view[y*VIEW_W+x]=pixel;
    }
    camera_on(&c,0);
    shot(&c,"00-start");
    camera_tick(&c,650);
    shot(&c,"01-home");
    /* Even SETTINGS needs two columns of the selection colour between
     * lettering and border. Keep that margin in every menu state. */
    for(int i=0;i<3;i++) {
        c.menu=i;
        draw(&c,lcd,view);
        for(int y=48;y<55;y++) for(int pad=24;pad<=25;pad++) {
            int middle=y*LCD_W+28+52*i;
            assert(lcd[middle-pad]==SUN && lcd[middle+pad]==SUN);
        }
    }
    c.menu=0;
    camera_key(&c,PLAY,false,700);
    c.settings.prefs.photo_stamp=2;
    c.settings.prefs.raw=true;
    c.settings.active=3;
    shot(&c,"02-photo");
    c.media_count=12;
    camera_key(&c,PLAY,false,900);
    camera_finished(&c,c.job,OK,940);
    shot(&c,"03-gallery");
    camera_key(&c,PLAY,true,3000);
    shot(&c,"04-delete");
    camera_key(&c,PLAY,false,3200);
    shot(&c,"05-confirm");
    c.mode=OPTIONS;
    shot(&c,"06-options");
    c.row=REMEMBER;
    shot(&c,"07-remember");
    c.row=START_SOUND;
    shot(&c,"08-sounds");
    c.row=SET_DATE;
    camera_key(&c,PLAY,false,3400);
    shot(&c,"09-clock");
    c.mode=RECORDING; c.seconds=95;
    shot(&c,"10-movie");
    c.mode=USB_CARD;
    shot(&c,"11-connection");
    camera_attached(&c,false,3300);
    camera_offer(&c,1,2,3,3310);
    shot(&c,"12-install");
    c.mode=INSTALLING;shot(&c,"13-install");
    c.mode=RESTART_REQUIRED;shot(&c,"14-restart");
    return 0;
}
