#include "pixels.h"

static void splash(u16 *b) {
    static const u16 colors[]={CREAM,SUN,TANGERINE,BERRY,INK,VIOLET,BLUE,MINT,CREAM,LILAC};
    enum { W=66,H=28 };
    static const u8 pixels[H*W/2]={
        #include "mark.inc"
    };
    /* Every palette square maps exactly to four physical screen pixels. */
    for(int y=0;y<H;y++) for(int x=0;x<W/2;x++) {
        unsigned n=pixels[y*(W/2)+x];
        u16 *p=b+(y*2+LCD_H/2-H)*LCD_W+(LCD_W/2-W)+4*x;
        p[0]=p[1]=p[LCD_W]=p[LCD_W+1]=colors[n>>4];
        p[2]=p[3]=p[LCD_W+2]=p[LCD_W+3]=colors[n&15];
    }
}
static void battery(u16 *b,int x,int y,int level,u16 ink) {
    box(b,x,y,15,9,ink);
    box(b,x+15,y+2,2,5,ink);
    box(b,x+1,y+1,13,7,CREAM);
    if(level<0) label(b,x+5,y+1,"?",INK);
    else for(int i=0;i<level && i<3;i++) box(b,x+2+4*i,y+2,3,5,level==1?BERRY:INK);
}
static void camera_icon(u16 *b,int x,int y,bool video) {
    box(b,x+3,y,9,3,INK); box(b,x+2,y,4,1,BERRY);
    box(b,x,y+3,23,15,INK); box(b,x+2,y+5,19,11,video?LILAC:SUN);
    if(video) {
        for(int i=0;i<5;i++) box(b,x+23+i,y+8-i,1,6+2*i,INK);
        disk(b,x+11,y+10,4,BERRY);
    } else {
        disk(b,x+12,y+10,6,INK); disk(b,x+12,y+10,4,BLUE);
        disk(b,x+12,y+10,3,VIOLET); box(b,x+10,y+8,2,2,CREAM);
        box(b,x+3,y+6,3,2,CREAM);
    }
}
static void calendar(u16 *b,int x,int y) {
    box(b,x,y+2,20,17,INK); box(b,x+2,y+4,16,13,CREAM);
    box(b,x+2,y+4,16,3,BERRY);
    for(int i=0;i<2;i++) box(b,x+4+10*i,y,2,5,INK);
    for(int j=0;j<2;j++) for(int i=0;i<3;i++) box(b,x+4+i*5,y+9+4*j,3,2,INK);
    box(b,x+8,y+12,5,4,BLUE);
}
static void play_key(u16 *b,int x,int y) {
    box(b,x,y,13,12,CREAM);
    box(b,x+1,y+1,11,10,INK);
    for(int i=0;i<5;i++) box(b,x+4+i,y+2+i,1,9-2*i,MINT);
}
static void menu(const Camera *c,u16 *b) {
    box(b,0,0,160,14,INK);
    label(b,6,4,c->remote?"USB REMOTE":"SELECT MODE",CREAM);
    battery(b,137,2,c->battery,CREAM);
    static const char titles[][10]={"PHOTO","VIDEO","SETTINGS"};
    for(int i=0;i<3;i++) {
        int x=28+52*i;
        if(c->menu==i) {
            box(b,x-26,20,53,42,INK);
            box(b,x-25,19,51,41,SUN);
            box(b,x-23,20,47,1,CREAM);
        }
        if(i==2) calendar(b,x-10,23);
        else camera_icon(b,x-(i?14:11),24,i);
        center(b,x,48,titles[i],INK);
    }
    for(int j=0;j<5;j++) {
        box(b,9-j,70+j,2*j+1,1,INK);
        box(b,21-j,74-j,2*j+1,1,INK);
    }
    label(b,31,69,"MOVE",INK);
    box(b,91,65,66,15,INK);
    play_key(b,95,66);
    label(b,114,69,!c->sensor_ready && c->media_count && c->menu!=2?"GALLERY":"SELECT",CREAM);
}
static void options(const Camera *c,u16 *b) {
    bool shortcut=c->mode==SHORTCUT;
    int start=shortcut?START_MODE:0,end=shortcut?FORMAT_CARD:N_OPTIONS;
    const char *heading=c->row<START_MODE?"DATE AND TIME":c->row<START_SOUND?"CAMERA SETTINGS":
                        c->row<FORMAT_CARD?"SOUND SETTINGS":"STORAGE";
    box(b,0,0,160,14,INK);
    label(b,4,4,heading,CREAM);
    char count[]="00/00";
    number(count,2,c->row-start+1); number(count+3,2,end-start);
    label(b,120,4,count,MINT);
    int top=limit(c->row-1,start,end-3);
    for(int i=0;i<3;i++) {
        int row=top+i,y=14+i*22;
        bool selected=row==c->row;
        if(selected) { box(b,0,y,154,22,SUN); box(b,0,y,3,22,BERRY); }
        const char *name=option_label(row),*value=option_value(c,row);
        bool tall=text_width(name)+text_width(value)>132;
        label(b,6,y+(tall?2:8),name,INK);
        label(b,150-text_width(value),y+(tall?12:8),value,selected?VIOLET:BERRY);
    }
    box(b,155,14,5,66,INK); box(b,156,15,3,64,LILAC);
    box(b,155,15+(c->row-start)*52/(end-start-1),5,12,BLUE);
}
static void date_entry(const Camera *c,u16 *b) {
    box(b,0,0,160,14,INK);
    label(b,6,4,"SET DATE AND TIME",CREAM);
    char s[20];
    stamp(s,c->edit,ORDER_YMD,true);
    s[16]=0;
    int pos[]={0,5,8,11,14};
    box(b,30+6*pos[c->field],30,c->field?15:27,16,SUN);
    label(b,32,34,s,INK);
    center(b,80,61,c->field==4?"PLAY TO SAVE":"PLAY TO ADVANCE",VIOLET);
}
static void action_dialog(const Camera *c,u16 *b) {
    bool ask=c->mode==CONFIRM;
    const char *title=!ask?"DELETE":c->destructive==FORMAT?"ERASE ENTIRE CARD?":
        c->destructive==DELETE_ONE?(c->video_file?"DELETE THIS VIDEO?":"DELETE THIS PHOTO?"):"DELETE ALL MEDIA?";
    box(b,0,0,160,18,ask?BERRY:INK);
    center(b,80,6,title,CREAM);
    for(int i=0;i<2;i++) {
        int y=24+25*i;
        if(c->choice==i) box(b,11,y,138,20,i && ask?BERRY:SUN);
        const char *text=ask?(i?(c->destructive==FORMAT?"ERASE CARD":"DELETE"):"CANCEL"):
                                (i?"ALL PHOTOS AND VIDEOS":"CURRENT FILE");
        center(b,80,y+7,text,c->choice==i && i && ask?CREAM:INK);
    }
}
static void flash(u16 *b,int x,int y,int mode) {
    for(int i=0;i<7;i++) {
        box(b,x+4-i/2,y+i,5,1,SUN);
        box(b,x+6-i/2,y+6+i,5-(i>>1),1,SUN);
    }
    if(mode==FLASH_AUTO) label(b,x+12,y+6,"A",MINT);
    if(mode==FLASH_OFF) for(int i=0;i<14;i++) box(b,x+12-i,y+i,2,1,CREAM);
}
static void film_icon(u16 *b,const Settings *s,int x,int y) {
    int a=active_index(s);
    if(a>=ORIGINALS) {
        const u16 *icon=s->films[a-ORIGINALS].icon;
        for(int j=0;j<16;j++) for(int i=0;i<16;i++,icon++) if(*icon)
            b[(y+j)*LCD_W+x+i]=*icon;
    } else if(a) {
        u16 colors[]={CREAM,TANGERINE,BLUE,CREAM,SUN,BLUE,MINT,BERRY,BERRY,BLUE,SUN,LILAC};
        static const char symbols[][4]={"","W","C","BW","F","PC","+","87","R","B","Y","G"};
        box(b,x,y,16,16,colors[a]);
        box(b,x+1,y+1,14,14,INK);
        center(b,x+8,y+5,symbols[a],colors[a]);
    }
}
static void trash(u16 *b) {
    box(b,0,65,78,15,INK);
    box(b,4,69,11,2,SUN); box(b,7,67,5,2,SUN); box(b,5,72,9,7,SUN);
    box(b,7,73,2,5,INK); box(b,11,73,1,5,INK);
    label(b,19,70,"HOLD",CREAM);
    play_key(b,46,67);
    label(b,63,70,"2S",CREAM);
}
static void preview(const Camera *c,u16 *b,const u16 *view) {
    box(b,0,0,160,80,INK);
    bool playback=c->mode==PLAYBACK || c->mode==MOVIE || c->mode==PAUSED;
    bool photo=c->mode==PHOTO || c->mode==SAVING;
    const Preferences *p=&c->settings.prefs;
    if(playback && !c->media_count) { center(b,80,37,"NO FILES",CREAM); return; }
    if(view) for(int y=0;y<LCD_H;y++)
        bytes(b+y*160+VIEW_LEFT,view+VIEW_W*y,VIEW_W*sizeof(u16));
    else box(b,VIEW_LEFT,0,VIEW_W,80,LILAC);
    battery(b,138,4,c->battery,CREAM);
    if(playback) {
        if(c->mode==PLAYBACK) trash(b);
        const char *type=c->mode==PAUSED?"II":c->mode==MOVIE?">":c->video_file?"AVI":"JPG";
        label(b,4,5,type,MINT);
        if(c->media_count<=9999) {
            char num[]="0000";
            number(num,4,c->current+1);
            label(b,135,69,num,CREAM);
        }
    } else {
        bool date=photo?p->photo_stamp:p->video_stamp;
        if(date) { box(b,3,2,21,20,CREAM); calendar(b,3,2); }
        if(photo) {
            flash(b,4,date?27:4,p->flash);
            film_icon(b,&c->settings,139,27);
            label(b,4,69,p->raw && c->card?"RAW":"JPG",CREAM);
        } else if(c->mode==RECORDING) {
            char t[]="00:00";
            number(t,2,c->seconds/60); number(t+3,2,c->seconds%60);
            box(b,56,1,49,13,INK); disk(b,64,7,4,BERRY); label(b,72,4,t,CREAM);
        } else label(b,4,69,"AVI",CREAM);
    }
}
static void message(const Camera *c,u16 *b) {
    static const char notices[][22]={
        "","CHECK IMAGE SENSOR","INSERT A CARD","CHARGE BATTERY","STORAGE FULL",
        "CANNOT READ FILE","SAVE FAILED","NO FILES","SAVED","","","SET THE CLOCK","CHECK CARD","UPDATE STOPPED"
    };
    const char *s=notices[c->notice];
    if(c->mode==SAVING || c->mode==FINISHING) s="SAVING...";
    if(c->notice==FLASH_MESSAGE) s=c->settings.prefs.flash==FLASH_AUTO?"FLASH AUTO":
                                      c->settings.prefs.flash==FLASH_ON?"FLASH ON":"FLASH OFF";
    if(c->notice==NAME_MESSAGE) s=film_name(&c->settings);
    if(!*s) return;
    int width=text_width(s)+12;
    bool info=c->notice==NAME_MESSAGE || c->notice==FLASH_MESSAGE || c->notice==SAVED || c->notice==OK;
    if(!info) box(b,0,0,LCD_W,15,BERRY);
    else box(b,80-width/2,1,width,14,INK);
    center(b,80,5,s,info?MINT:CREAM);
}
void draw(const Camera *c,u16 *lcd,const u16 *view) {
    box(lcd,0,0,160,80,CREAM);
    switch(c->mode) {
    case ASLEEP: box(lcd,0,0,160,80,0); break;
    case SPLASH: case SHUTDOWN: splash(lcd); break;
    case REVIEW_UPDATE: {
        char title[24]="UPDATE TO ";
        unsigned pos=10;
        for(int i=0;i<3;i++) {
            if(i) title[pos++]='.';
            unsigned n=c->upgrade[i],length=n>=100?3:n>=10?2:1;
            number(title+pos,length,n);
            pos+=length;
        }
        title[pos++]='?';title[pos]=0;
        box(lcd,0,0,LCD_W,17,INK);
        center(lcd,80,5,title,CREAM);
        for(int i=0;i<2;i++) {
            int y=21+21*i;
            if(c->choice==i) box(lcd,12,y,136,18,i?BERRY:SUN);
            center(lcd,80,y+5,i?"INSTALL":"CANCEL",i && c->choice==i?CREAM:INK);
        }
        center(lcd,80,68,"SHUTTER TO SELECT",VIOLET);
        break;
    }
    case INSTALLING:
        center(lcd,80,24,"UPDATING HACKMERA",INK);
        center(lcd,80,48,"KEEP POWER ON",BERRY);
        break;
    case RESTART_REQUIRED:
        center(lcd,80,9,"UPDATE READY",INK);
        center(lcd,80,34,"SHUTTER TO TURN OFF",VIOLET);
        center(lcd,80,58,"THEN TURN ON",INK);
        break;
    case MENU: menu(c,lcd); break;
    case OPTIONS: case SHORTCUT: options(c,lcd); break;
    case SET_CLOCK: date_entry(c,lcd); break;
    case DELETE_MENU: case CONFIRM: action_dialog(c,lcd); break;
    case USB_CARD: case USB_WEBCAM:
        camera_icon(lcd,68,13,c->mode==USB_WEBCAM);
        center(lcd,80,43,c->mode==USB_CARD?"USB STORAGE":"USB WEBCAM",INK);
        center(lcd,80,61,"CONNECTED",BERRY);
        break;
    default: preview(c,lcd,view); break;
    }
    message(c,lcd);
}
