#include "camera.h"

/* Inline strings keep the same tables usable at any load address in
 * the isolated RAM test. No pointer fixups during startup. */
static const char labels[N_OPTIONS][22]={
    "PHOTO STAMP","VIDEO STAMP","DATE ORDER","SET DATE AND TIME",
    "START IN","PHOTO FORMAT","EXTRA DETAIL","PHOTO FLASH","REMEMBER LAST FILTER",
    "STARTUP SOUND","SHUTDOWN SOUND","SHUTTER SOUND","BUTTON CLICKS","SYSTEM BEEP","FORMAT CARD"
};
const char *option_label(int row) { return labels[row]; }
static const char toggle[][4]={"OFF","ON"};
const char *option_value(const Camera *c,int row) {
    const Preferences *p=&c->settings.prefs;
    static const char stamps[][12]={"OFF","DATE","DATE+TIME"};
    static const char order[][4]={"YMD","DMY","MDY"};
    static const char starts[][8]={"MENU","PHOTO","VIDEO"};
    static const char flash[][6]={"AUTO","ON","OFF"};
    switch(row) {
    case PHOTO_STAMP: return stamps[p->photo_stamp];
    case VIDEO_STAMP: return toggle[p->video_stamp];
    case DATE_ORDER: return order[p->order];
    case SET_DATE: case FORMAT_CARD: return ">";
    case START_MODE: return starts[p->start];
    case IMAGE_FORMAT: return p->raw?"RAW+JPG":"JPG";
    case PHOTO_DETAIL: return toggle[p->detail];
    case FLASH_CHOICE: return flash[p->flash];
    case REMEMBER: return toggle[p->remember];
    default: return toggle[(p->sounds>>(row-START_SOUND)) & 1];
    }
}
static void sound(Camera *c,int effect) {
    c->sound=(c->settings.prefs.sounds&(1<<effect))?effect:-1;
}
static void enter(Camera *c,Mode m,u32 now) {
    c->entered=now;
    c->mode=m;
    c->notice=OK;
    c->choice=0;
}
static void tell(Camera *c,Notice n,u32 now) {
    c->notice=n;
    c->notice_until=now+(n==NAME_MESSAGE || n==FLASH_MESSAGE ? 1050:2200);
    if(n!=NAME_MESSAGE && n!=FLASH_MESSAGE && n!=SAVED) sound(c,SND_ALERT);
}
static void submit(Camera *c,Action a) {
    c->job=(Job){a,++c->epoch,c->current};
}
void camera_init(Camera *c) {
    clear(c,sizeof *c);
    settings_init(&c->settings);
    c->sound=-1;
    c->battery=-1;
    c->first_year=2000;
}
void camera_on(Camera *c,u32 now) {
    if(c->mode!=ASLEEP) return;
    c->power_pending=false;
    c->last_input=now;
    c->menu=0;
    enter(c,SPLASH,now);
    if(c->battery==0) tell(c,LOW_BATTERY,now);
    else sound(c,SND_START);
}
static void preview(Camera *c,Mode m,u32 now) {
    if(!c->sensor_ready) {
        enter(c,MENU,now);
        tell(c,BAD_SENSOR,now);
        return;
    }
    enter(c,m,now);
}
static void shutdown(Camera *c,u32 now) {
    if(c->job.action!=NO_WORK) { c->power_pending=true; return; }
    if(c->mode==RECORDING) {
        c->power_pending=true;
        enter(c,FINISHING,now);
        submit(c,STOP_VIDEO);
        return;
    }
    if(c->mode==MOVIE || c->mode==PAUSED) {
        c->power_pending=true;
        submit(c,STOP_MOVIE);
        return;
    }
    enter(c,SHUTDOWN,now);
    sound(c,SND_STOP);
}
static void change(Camera *c,int direction,u32 now) {
    Preferences *p=&c->settings.prefs;
    switch(c->row) {
    case PHOTO_STAMP: p->photo_stamp=wrap(p->photo_stamp,direction,3); break;
    case VIDEO_STAMP: p->video_stamp^=1; break;
    case DATE_ORDER: p->order=wrap(p->order,direction,3); break;
    case SET_DATE:
        c->edit=clock_valid(c->now) && c->now.year>=c->first_year?
            c->now:(Clock){c->first_year,1,1,0,0,0};
        c->field=0;
        enter(c,SET_CLOCK,now);
        return;
    case START_MODE: p->start=wrap(p->start,direction,3); break;
    case IMAGE_FORMAT: p->raw^=1; break;
    case PHOTO_DETAIL: p->detail^=1; break;
    case FLASH_CHOICE: p->flash=wrap(p->flash,direction,3); break;
    case REMEMBER: p->remember^=1; break;
    case FORMAT_CARD:
        if(!c->card) { tell(c,NEED_CARD,now); return; }
        c->destructive=FORMAT;
        enter(c,CONFIRM,now);
        return;
    default: p->sounds^=1u<<(c->row-START_SOUND); break;
    }
    c->dirty=true;
}
static void gallery(Camera *c,u32 now) {
    c->from=c->mode;
    enter(c,PLAYBACK,now);
    if(!c->media_count) { tell(c,NO_FILES,now); return; }
    c->current=c->media_count-1;
    submit(c,LOAD_FILE);
}
void camera_offer(Camera *c,u8 major,u8 minor,u8 patch,u32 now) {
    if(c->attached || c->mode!=MENU || c->job.action!=NO_WORK) return;
    c->upgrade[0]=major;c->upgrade[1]=minor;c->upgrade[2]=patch;
    c->last_input=now;
    enter(c,REVIEW_UPDATE,now);
}
void camera_key(Camera *c,Button key,bool held,u32 now) {
    int dir=key==DOWN?1:key==UP?-1:0;
    c->last_input=now;
    if(c->mode==ASLEEP) { if(held && key==POWER) camera_on(c,now); return; }
    if(c->mode==USB_CARD || c->mode==USB_WEBCAM || c->mode==SHUTDOWN) return;
    if(key==POWER && held) { shutdown(c,now); return; }
    if(c->job.action!=NO_WORK || c->mode==SPLASH) return;
    if(held) {
        if(c->mode==PHOTO && key==PLAY) {
            c->settings.prefs.flash=wrap(c->settings.prefs.flash,1,3);
            c->dirty=true;
            tell(c,FLASH_MESSAGE,now);
        } else if(c->mode==PHOTO && key==UP) {
            c->row=START_MODE;
            enter(c,SHORTCUT,now);
        } else if(c->mode==PLAYBACK && c->media_count && key==PLAY) {
            enter(c,DELETE_MENU,now);
        }
        return;
    }
    sound(c,SND_KEY);
    bool ok=key==PLAY || key==SHUTTER;
    switch(c->mode) {
    case REVIEW_UPDATE:
        if(dir) c->choice^=1;
        else if(key==POWER || key==PLAY || (key==SHUTTER && !c->choice)) enter(c,MENU,now);
        else if(key==SHUTTER) {
            enter(c,INSTALLING,now);
            submit(c,APPLY_UPDATE);
        }
        break;
    case RESTART_REQUIRED:
        if(ok || key==POWER) shutdown(c,now);
        break;
    case MENU:
        if(dir) c->menu=wrap(c->menu,dir,3);
        if(key==PLAY && !c->sensor_ready && c->media_count && c->menu!=2)
            gallery(c,now);
        else if(ok) {
            if(c->menu==2) { c->row=0; enter(c,OPTIONS,now); }
            else preview(c,c->menu?VIDEO:PHOTO,now);
        }
        break;
    case PHOTO: case VIDEO:
        if(key==POWER) enter(c,MENU,now);
        else if(key==PLAY) gallery(c,now);
        else if(dir && c->mode==PHOTO) {
            step_film(&c->settings,dir);
            if(c->settings.prefs.remember) c->dirty=true;
            tell(c,NAME_MESSAGE,now);
        } else if(key==SHUTTER) {
            if(!c->sensor_ready) { tell(c,BAD_SENSOR,now); break; }
            if(c->battery==0) { tell(c,LOW_BATTERY,now); break; }
            if(c->mode==VIDEO) {
                if(!c->card) tell(c,NEED_CARD,now);
                else submit(c,START_VIDEO);
            } else if(!c->card && c->media_count>=2) tell(c,NO_SPACE,now);
            else {
                enter(c,SAVING,now);
                submit(c,TAKE_PHOTO);
            }
        }
        break;
    case RECORDING:
        if(key==SHUTTER || key==POWER) {
            enter(c,FINISHING,now);
            submit(c,STOP_VIDEO);
        }
        break;
    case PLAYBACK:
        if(key==POWER || key==PLAY) {
            if(c->from==MENU) enter(c,MENU,now);
            else preview(c,c->from,now);
        }
        else if(c->media_count && dir) {
            c->current=wrap(c->current,dir,c->media_count);
            submit(c,LOAD_FILE);
        } else if(c->media_count && key==SHUTTER && c->video_file) submit(c,PLAY_MOVIE);
        break;
    case MOVIE: case PAUSED:
        if(key==POWER || key==PLAY) submit(c,STOP_MOVIE);
        else if(key==SHUTTER) submit(c,c->mode==MOVIE?PAUSE_MOVIE:PLAY_MOVIE);
        break;
    case DELETE_MENU:
        if(key==POWER) enter(c,PLAYBACK,now);
        else if(dir) c->choice^=1;
        else if(ok) {
            c->destructive=c->choice?DELETE_ALL:DELETE_ONE;
            enter(c,CONFIRM,now);
        }
        break;
    case CONFIRM:
        if(dir) c->choice^=1;
        else if(key==POWER || (ok && !c->choice)) enter(c,c->destructive==FORMAT?OPTIONS:PLAYBACK,now);
        else if(ok) submit(c,c->destructive);
        break;
    case OPTIONS:
        if(key==POWER) enter(c,MENU,now);
        else if(dir) c->row=wrap(c->row,dir,N_OPTIONS);
        else if(ok) change(c,1,now);
        break;
    case SET_CLOCK:
        if(key==POWER) enter(c,OPTIONS,now);
        else if(dir) clock_edit(&c->edit,c->field,-dir,c->first_year);
        else if(ok) {
            if(c->field<4) ++c->field;
            else { c->edit.second=0; submit(c,SAVE_CLOCK); }
        }
        break;
    case SHORTCUT:
        if(key==POWER || key==SHUTTER) preview(c,PHOTO,now);
        else if(dir) change(c,dir,now);
        else if(key==PLAY) c->row=START_MODE+wrap(c->row-START_MODE,1,FORMAT_CARD-START_MODE);
        break;
    default: break;
    }
}
static void link(Camera *c,u32 now) {
    if(c->remote || !c->attached || c->job.action!=NO_WORK || c->mode==SHUTDOWN || c->mode==ASLEEP || c->mode==RESTART_REQUIRED) return;
    if(c->mode==RECORDING) { enter(c,FINISHING,now); submit(c,STOP_VIDEO); return; }
    if(c->mode==MOVIE || c->mode==PAUSED) { submit(c,STOP_MOVIE); return; }
    enter(c,c->card?USB_CARD:USB_WEBCAM,now);
}
void camera_attached(Camera *c,bool attached,u32 now) {
    c->attached=attached;
    if(attached) link(c,now);
    else if(c->mode==USB_CARD || c->mode==USB_WEBCAM) {
        c->last_input=now;
        enter(c,MENU,now);
    }
}
void camera_movie_end(Camera *c,u32 now) {
    if(c->mode==MOVIE || c->mode==PAUSED) enter(c,PLAYBACK,now);
}
bool camera_finished(Camera *c,Job job,Notice result,u32 now) {
    if(!job.action || job.serial!=c->job.serial || job.action!=c->job.action) return false;
    c->job.action=NO_WORK;
    switch(job.action) {
    case APPLY_UPDATE:
        enter(c,result==OK?RESTART_REQUIRED:MENU,now);
        break;
    case TAKE_PHOTO:
        enter(c,c->sensor_ready?PHOTO:MENU,now);
        if(result==OK) { ++c->media_count; sound(c,SND_CAPTURE); }
        break;
    case START_VIDEO:
        if(result==OK) { c->record_at=now; c->seconds=0; enter(c,RECORDING,now); }
        break;
    case STOP_VIDEO:
        enter(c,VIDEO,now);
        if(result==OK) ++c->media_count;
        break;
    case LOAD_FILE:
        if(result!=OK) c->video_file=false;
        break;
    case PLAY_MOVIE: case PAUSE_MOVIE: case STOP_MOVIE:
        enter(c,result!=OK || job.action==STOP_MOVIE?PLAYBACK:job.action==PLAY_MOVIE?MOVIE:PAUSED,now);
        break;
    case DELETE_ONE: case DELETE_ALL:
        enter(c,PLAYBACK,now);
        if(result==OK) {
            if(job.action==DELETE_ALL || c->media_count<=1) c->media_count=0;
            else --c->media_count;
            if(!c->media_count) tell(c,NO_FILES,now);
            else {
                if(c->current>=c->media_count) --c->current;
                submit(c,LOAD_FILE);
            }
        }
        break;
    case FORMAT:
        if(result==OK) c->media_count=0;
        enter(c,OPTIONS,now);
        break;
    case SAVE_CLOCK:
        if(result==OK) c->now=c->edit;
        enter(c,OPTIONS,now);
        break;
    case END_SESSION:
        enter(c,ASLEEP,now);
        c->power_pending=false;
        return true;
    default: break;
    }
    if(result!=OK) tell(c,result,now);
    if(c->power_pending) shutdown(c,now);
    else if(c->attached) link(c,now);
    return true;
}
void camera_tick(Camera *c,u32 now) {
    if(c->notice && (int32_t)(now-c->notice_until)>=0) c->notice=OK;
    if(c->mode==REVIEW_UPDATE && now-c->last_input>=60000) enter(c,MENU,now);
    if(c->mode==SPLASH && now-c->entered>=(c->battery==0?2000u:620u)) {
        if(c->battery==0) shutdown(c,now);
        else if(c->attached) link(c,now);
        else if(c->settings.prefs.start) preview(c,c->settings.prefs.start==1?PHOTO:VIDEO,now);
        else enter(c,MENU,now);
    } else if(c->mode==SHUTDOWN && now-c->entered>=450 && !c->job.action) submit(c,END_SESSION);
    else if(c->mode==RECORDING) {
        c->seconds=(now-c->record_at)/1000;
        if(!c->card || c->battery==0) { enter(c,FINISHING,now); submit(c,STOP_VIDEO); }
    } else if((c->mode==PHOTO || c->mode==VIDEO || c->mode==MENU ||
               c->mode==PLAYBACK || c->mode==OPTIONS) && now-c->last_input>=180000 && !c->attached)
        shutdown(c,now);
}
void camera_buttons(Camera *c,Keys *keys,unsigned mask,u32 now) {
    /* Never turn one grip into Select and Confirm. Include a button still
     * being debounced on release. Require a quiet interval after overlap. */
    if(c->mode==REVIEW_UPDATE || c->mode==CONFIRM || c->mode==DELETE_MENU) {
        unsigned down=mask;
        for(unsigned i=0;i<KEYS;i++)
            if(keys->key[i].stable || keys->key[i].raw) down|=1u<<i;
        if(down&(down-1u)) {
            c->choice=0;
            keys->suppress=true;
            clear(keys->key,sizeof keys->key);
            keys->key[POWER].changed=now;
        }
    }
    if(keys->suppress) {
        if(mask) keys->key[POWER].changed=now;
        else if(now-keys->key[POWER].changed>=24) keys->suppress=false;
        return;
    }
    Mode origin=c->mode;
    for(unsigned i=0;i<KEYS;i++) {
        Key *k=keys->key+i;
        bool down=(mask>>i)&1;
        /* A clip may end while Play is down. Its release cannot become
         * a Gallery exit or a delete hold. Capture before debounce and
         * do not replace the origin during a bouncing release. */
        if(down!=k->raw) {
            if(down && !k->stable) k->origin=(u8)origin;
            k->raw=down;
            k->changed=now;
        }
        if(k->origin!=(u8)c->mode) k->origin=255;
        if(now-k->changed<24) continue;
        if(k->stable!=down) {
            k->stable=down;
            if(down) { k->pressed=now; k->held=false; }
            else if(!k->held && k->origin!=255) camera_key(c,i,false,now);
        }
        unsigned duration=i==POWER?(c->mode==ASLEEP?3000:2000):
                          i==PLAY && c->mode==PLAYBACK?2000:700;
        bool supports_hold=i==POWER || (i==PLAY && (c->mode==PLAYBACK || c->mode==PHOTO)) ||
                           (i==UP && c->mode==PHOTO);
        if(down && !k->held && supports_hold && now-k->pressed>=duration) {
            k->held=true;
            if(i==POWER || k->origin!=255) camera_key(c,i,true,now);
        }
    }
}
