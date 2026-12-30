#include "live.h"

static void reset(Replay *s,unsigned flags) {
    Camera *c=&s->camera;
    camera_init(c);
    clear(&s->keys,sizeof s->keys);
    s->ms=(flags&16)?0xffffff00u:0;
    c->sensor_ready=!(flags&1);
    c->card=!(flags&2);
    c->battery=(flags&4)?0:3;
    c->media_count=(flags&8)?2:0;
    c->now=(Clock){2028,2,29,23,58,50};
    if(flags&32) {
        c->settings.count=1;
        c->settings.films[0].id=1995;
        bytes(c->settings.films[0].name,"TEST",4);
    }
    if(!(flags&64)) camera_on(c,s->ms);
    s->started=true;
}
static void report(const Replay *s,u8 p[32]) {
    const Camera *c=&s->camera;
    const Preferences *f=&c->settings.prefs;
    p[0]=c->mode; p[1]=c->menu; p[2]=c->row; p[3]=c->choice;
    p[4]=c->job.action; p[5]=c->notice; p[6]=active_index(&c->settings); p[7]=f->flash;
    p[8]=f->photo_stamp; p[9]=f->start; p[10]=f->raw; p[11]=f->detail;
    p[12]=c->field; p[13]=s->keys.suppress; p[14]=c->power_pending; p[15]=c->dirty;
    store32(p+16,s->ms); store32(p+20,c->media_count);
    store32(p+24,c->current); store32(p+28,c->seconds);
}
bool replay_step(Replay *s,unsigned op,u16 value,u8 result[32]) {
    Camera *c=&s->camera;
    if(op==LAB_SCENE) {
        if(value>127) return false;
        reset(s,value);
    } else if(!s->started) return false;
    else if(op==LAB_SAMPLE) {
        s->ms+=value>>KEYS;
        camera_buttons(c,&s->keys,value&((1u<<KEYS)-1),s->ms);
        camera_tick(c,s->ms);
    } else if(op==LAB_RESULT) {
        /* Model completion of the exact outstanding job without running it.
         * Bit 15 marks a synthetic clip for playback. */
        Action expected=value&255;
        unsigned outcome=(value>>8)&127;
        if(!expected || expected!=c->job.action || expected>=APPLY_UPDATE ||
           outcome>UPDATE_FAILED || ((value&32768) && expected!=LOAD_FILE)) return false;
        if(expected==LOAD_FILE) c->video_file=(value&32768)!=0;
        if(!camera_finished(c,c->job,(Notice)outcome,s->ms)) return false;
    } else return false;
    report(s,result);
    return true;
}
