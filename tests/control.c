#include "pixels.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static void load(u8 *data,const char *name,int len) {
    FILE *f=fopen(name,"rb");
    assert(f && fread(data,1,len,f)==(unsigned)len && fgetc(f)==EOF);
    fclose(f);
}
static void configs(void) {
    Settings s;
    settings_init(&s);
    u8 cfg[CFG_V2],state[SAVED_BYTES];
    assert(!s.prefs.raw && s.prefs.detail && !s.count);
    load(cfg,"tests/data/v1.hmf",CFG_V1);
    assert(settings_import(&s,cfg,CFG_V1));
    assert(s.count==1 && s.prefs.raw && s.prefs.flash==1 && s.films[0].look.size==4);
    load(cfg,"tests/data/v2.hmf",CFG_V2);
    assert(settings_import(&s,cfg,CFG_V2));
    assert(s.count==2 && !strcmp(s.films[0].name,"LODZ 1995"));
    assert(s.films[0].look.brightness==-64 && s.films[0].look.size==4);
    s.prefs.filters=1;
    step_film(&s,1);
    assert(active_index(&s)==12 && !strcmp(film_name(&s),"LODZ 1995"));
    s.prefs.photo_stamp=STAMP_TIME;
    settings_save(&s,state);
    Settings other;
    settings_init(&other);
    assert(!settings_restore(&other,state,sizeof state));
    assert(settings_import(&other,cfg,CFG_V2));
    assert(settings_restore(&other,state,sizeof state));
    assert(other.active==s.active && other.prefs.photo_stamp==2 && other.prefs.filters==1);
    assert(!settings_restore(&other,state,sizeof state));
    for(unsigned i=0;i<sizeof state;i++) {
        state[i]^=1;
        s.generation=0;
        assert(!settings_restore(&s,state,sizeof state));
        state[i]^=1;
    }
    for(unsigned i=0;i<sizeof cfg;i+=19) {
        cfg[i]^=1;
        assert(!settings_import(&s,cfg,CFG_V2));
        cfg[i]^=1;
    }
    cfg[32+24+11]=0;
    store32(cfg+4,fingerprint(cfg+8,CFG_V2-8));
    assert(!settings_import(&s,cfg,CFG_V2));
    assert(active_index(&s)==12);
    step_film(&s,-1);
    assert(active_index(&s)==0);
    step_film(&s,-1);
    assert(active_index(&s)==13);
    for(unsigned i=0;i<=CFG_V2;i++) assert(!settings_import(&s,cfg,i));
}
static void calendar_test(void) {
    char text[20];
    Clock t={2024,2,29,4,5,6};
    assert(stamp(text,t,ORDER_DMY,true)==19 && !strcmp(text,"29-02-2024 04:05:06"));
    clock_edit(&t,0,1,2000);
    assert(t.day==28 && stamp(text,t,ORDER_MDY,false)==10 && !strcmp(text,"02-28-2025"));
    clock_edit(&t,1,-1,2000);
    clock_edit(&t,1,-1,2000);
    assert(stamp(text,t,ORDER_YMD,true) && !strcmp(text,"2025-12-28 04:05:06"));
    for(int first=2000;first<=2099;first++) {
        t=(Clock){first,1,1,0,0,0};
        clock_edit(&t,0,-1,first);
        assert(t.year==2099);
        clock_edit(&t,0,1,first);
        assert(t.year==first);
        Camera menu;
        camera_init(&menu);
        menu.mode=OPTIONS;
        menu.first_year=first;
        menu.row=SET_DATE;
        camera_key(&menu,PLAY,false,0);
        assert(menu.mode==SET_CLOCK && menu.edit.year==first && clock_valid(menu.edit));
    }
    t.month=13;
    assert(!clock_valid(t) && !stamp(text,t,0,false));
    for(unsigned y=2000;y<=2099;y++) for(unsigned m=1;m<=12;m++) {
        t=(Clock){y,m,1,1,2,3};
        for(int i=0;i<33;i++) { assert(clock_valid(t)); clock_edit(&t,2,-1,2000); }
    }
}
static void audio_test(void) {
    int16_t one[3000],two[3000];
    for(int i=0;i<5;i++) {
        int n=sfx(i,0,one,3000),k=0;
        assert(n>0 && n<3000);
        while(k<n) k+=sfx(i,k,two+k,61);
        assert(k==n && !memcmp(one,two,2*n) && !sfx(i,n,two,100));
    }
}
static void finish(Camera *c,Action expected,u32 at) {
    Job job=c->job;
    assert(job.action==expected);
    assert(camera_finished(c,job,OK,at));
    assert(!camera_finished(c,job,OK,at));
}
static void chords(void) {
    Camera c;
    for(int test=0;test<4;test++) {
        camera_init(&c);
        c.mode=MENU;
        camera_offer(&c,1,1,0,0);
        Keys keys={0};
        unsigned arrow=1u<<(test&1?UP:DOWN);
        unsigned select=1u<<(test<2?PLAY:SHUTTER);
        for(unsigned t=0;t<270;t++) {
            unsigned mask=(t<120?arrow:0)|(t>40 && t<185?select:0);
            camera_buttons(&c,&keys,mask,t);
        }
        assert(c.job.action==NO_WORK && c.mode==REVIEW_UPDATE && !c.choice);
        c.mode=CONFIRM;
        c.destructive=DELETE_ALL;
        for(unsigned t=300;t<510;t++) camera_buttons(&c,&keys,t<420?arrow|select:0,t);
        assert(c.job.action==NO_WORK && c.mode==CONFIRM && !c.choice);
    }
}
static void end_of_clip(void) {
    for(unsigned key=POWER;key<KEYS;key++) {
        for(int variant=0;variant<3;variant++) {
            if(variant==2 && key!=PLAY) continue;
            Camera c;
            camera_init(&c);
            c.media_count=3;
            c.sensor_ready=c.video_file=true;
            c.mode=MOVIE;c.from=VIDEO;
            Keys keys={0};
            unsigned start=1000;
            /* Clip ends during debounce, after the press, or during a
             * Play hold that would mean Delete in the gallery. */
            unsigned end=start+(variant?55:15);
            unsigned release=start+(variant==2?2200:130);
            for(unsigned ms=start;ms<release+50;ms+=5) {
                if(ms==end) camera_movie_end(&c,ms);
                camera_buttons(&c,&keys,ms<release?1u<<key:0,ms);
            }
            assert(c.mode==PLAYBACK && !c.job.action && !c.current);
            for(unsigned ms=release+60;ms<release+200;ms+=5)
                camera_buttons(&c,&keys,ms<release+140?1u<<PLAY:0,ms);
            assert(c.mode==VIDEO);
        }
    }
}
static void controls(void) {
    end_of_clip();
    chords();
    Camera c;
    camera_init(&c);
    Keys keys={0};
    for(int i=0;i<3800;i++) camera_buttons(&c,&keys,i<3750?1:0,i);
    assert(c.mode==SPLASH);
    camera_tick(&c,3800);
    assert(c.mode==MENU);
    camera_key(&c,PLAY,false,4000);
    assert(c.mode==MENU && c.notice==BAD_SENSOR);
    c.media_count=1;
    camera_key(&c,PLAY,false,4020);
    assert(c.mode==PLAYBACK && c.job.action==LOAD_FILE);
    finish(&c,LOAD_FILE,4030);
    camera_key(&c,POWER,false,4040);
    assert(c.mode==MENU && !c.sensor_ready);
    c.media_count=0;
    c.sensor_ready=c.card=true;
    camera_key(&c,PLAY,false,4100);
    assert(c.mode==PHOTO);
    for(int i=4200;i<5200;i++) camera_buttons(&c,&keys,i<5100?1<<PLAY:0,i);
    assert(c.settings.prefs.flash==FLASH_ON && c.mode==PHOTO);
    camera_key(&c,SHUTTER,false,5200);
    camera_key(&c,SHUTTER,false,5250);
    assert(c.mode==SAVING);
    camera_attached(&c,true,5300);
    assert(c.mode==SAVING);
    finish(&c,TAKE_PHOTO,5400);
    assert(c.mode==USB_CARD && c.media_count==1);
    camera_attached(&c,false,5500);
    camera_key(&c,PLAY,false,5600);
    camera_key(&c,PLAY,false,5700);
    finish(&c,LOAD_FILE,5800);
    assert(c.mode==PLAYBACK);
    camera_key(&c,PLAY,true,8100);
    camera_key(&c,PLAY,false,8200);
    assert(c.mode==CONFIRM && c.choice==0);
    camera_key(&c,PLAY,false,8300);
    assert(c.mode==PLAYBACK && !c.job.action && c.media_count==1);
    camera_key(&c,PLAY,true,10600);
    camera_key(&c,PLAY,false,10700);
    camera_key(&c,DOWN,false,10800);
    camera_key(&c,PLAY,false,10900);
    finish(&c,DELETE_ONE,11000);
    assert(!c.media_count);
    camera_key(&c,POWER,false,11100);
    camera_key(&c,POWER,false,11200);
    camera_key(&c,DOWN,false,11300);
    camera_key(&c,PLAY,false,11400);
    assert(c.mode==VIDEO);
    c.card=false;
    camera_key(&c,SHUTTER,false,11500);
    assert(c.notice==NEED_CARD && !c.job.action);
    c.card=true;
    camera_key(&c,SHUTTER,false,11600);
    finish(&c,START_VIDEO,11700);
    camera_tick(&c,12700);
    assert(c.mode==RECORDING && c.seconds==1);
    camera_key(&c,POWER,true,14500);
    assert(c.mode==FINISHING && c.power_pending);
    finish(&c,STOP_VIDEO,14600);
    assert(c.mode==SHUTDOWN && c.media_count==1);
    camera_tick(&c,15100);
    finish(&c,END_SESSION,15200);
    assert(c.mode==ASLEEP);
}
static void exercise(void) {
    u32 random=1234,t=0xfffff000u;
    Camera c;
    camera_init(&c);
    c.sensor_ready=c.card=true;
    c.battery=2;
    u16 frame[LCD_W*LCD_H];
    for(unsigned i=0;i<50000;i++) {
        random=1664525u*random+1013904223u;
        t+=random>>23;
        camera_tick(&c,t);
        if(c.mode==ASLEEP) camera_on(&c,t);
        if(c.job.action) camera_finished(&c,c.job,(random%31==1)?WRITE_ERROR:OK,t);
        else if((random&255)==15) camera_attached(&c,!c.attached,t);
        else camera_key(&c,random%KEYS,(random>>16)%8==0,t);
        if(c.mode==SET_CLOCK) assert(clock_valid(c.edit));
        assert(c.row>=0 && c.row<N_OPTIONS && c.menu>=0 && c.menu<3);
        if(i%13==0) draw(&c,frame,NULL);
    }
}
int main(void) {
    configs();
    calendar_test();
    audio_test();
    controls();
    exercise();
    puts("PASS  Legacy files, clock, sound, controls and 50000 event transitions");
    return 0;
}
