#include "mods.h"
#include "font.h"

extern volatile int menu;
#define YELLOW 0xf609
static void fill(u16 *f,int x,int y,int w,int h,u16 c){
    for(int j=0;j<h;j++)for(int i=0;i<w;i++)f[(y+j)*160+x+i]=c;
}
static void text(u16 *f,int x,int y,const char *s,u16 c){
    while(*s && x<=155){
        const u8 *g=font[glyph(*s++)];
        for(int j=0;j<7;j++)for(int i=0;i<5;i++)
            if(g[j]&(16>>i))f[(y+j)*160+x+i]=c;
        x+=6;
    }
}
#ifdef HM_REMOTE_CANDIDATE
void remote_prompt(u16 *f){
    fill(f,0,0,160,14,0);
    text(f,17,3,"REMOTE - CONNECT USB",YELLOW);
}
#endif
/* Display order matches the cursor in Date & Time and the Photo shortcut.
   Remember has a second line. Both lines are one choice. */
static const char labels[][21]={
    "STARTUP MODE","PHOTO FORMAT","EXTRA DETAIL","PHOTO FLASH","REMEMBER LAST FILTER","PHOTO STAMP",
    "STARTUP SOUND","SHUTDOWN SOUND","SHUTTER SOUND","BUTTON CLICKS","SYSTEM BEEP"
};
static const char flashes[][5]={"AUTO","ON","OFF"};
static const char starts[][6]={"MENU","PHOTO","VIDEO"};
static const char *setting_value(int at,int date){
    int i=row_id(at);
    switch(i){
        case 0:return starts[state.start];
        case 1:
            if(!raw_probe_hooked())return "JPG ONLY";
            if(!date && usb_waiting())return "USB SHOT";
            return state.raw?"RAW + JPG":"JPG";
        case 2:return flashes[state.flash];
        case 3:return state.remember?"ON":"OFF";
        case 10:return stamp_mode()==2?"DATE+TIME":DATE_ENABLED?"DATE":"OFF";
        case 9:
            if(!raw_probe_hooked())return "UNAVAILABLE";
            return state.detail?"ON":"OFF";
        default:
            if(i==4 && RAM32(0x61bc)!=0xe3a00001)return "LOCKED ON";
            return state.sounds&(1<<(i-4))?"ON":"OFF";
    }
}
static void settings(u16 *f,int row,int date){
    int first=row<6?0:6;
    fill(f,0,0,160,80,YELLOW);
    fill(f,0,0,160,14,0);
    text(f,5,4,first?"SOUND SETTINGS":"CAMERA SETTINGS",YELLOW);
    if(date){
        int n=row+7;
        char position[6]={n<10?' ':'1','0'+(n<10?n:n-10),'/','1','8',0};
        text(f,119,4,position,0xffff);
    }else{
        text(f,136,4,first?"2/2":"1/2",0xffff);
    }
    /* Leave columns 154..159 for the native menu's scrollbar. The camera
       page uses five 9px rows and one 19px row. Audio uses five 13px rows. */
    int y=15;
    for(int at=first;at<(first?SETTING_ROWS:6);at++){
        int h=first?13:at==4?19:9;
        const char *v=setting_value(at,date);
        int x=149;
        for(int j=0;v[j];j++)x-=6;
        u16 ink=at==row?0xffff:0;
        if(at==row)fill(f,2,y,150,h-1,0);
        text(f,5,y+(first?3:1),labels[at],ink);
        if(at==4)text(f,5,y+10,"OR FILM SIMULATION",ink);
        text(f,x,y+(h-7)/2,v,at==row?YELLOW:0);
        y+=h;
    }
}
void date_settings(u16 *f,int row){settings(f,row,1);}
/* Replace the two-page marker in the right margin after either draw path.
   The 64-pixel track gives a 13-pixel thumb exactly 17 steps of 3 pixels.
   Omit the arrow beyond an endpoint, even though the cursor can wrap. */
void date_scrollbar(u16 *f,int at){
    fill(f,154,0,6,80,0);
    fill(f,156,8,2,64,0x528a);
    fill(f,155,8+3*at,4,13,0xffff);
    for(int i=0;i<3;i++){
        if(at>0)fill(f,156-i,2+i,2+i*2,1,YELLOW);
        if(at<17)fill(f,156-i,77-i,2+i*2,1,YELLOW);
    }
}
static int clip(int k,int n){return k>n?n:k<0?0:k;}
static void preview(u16 *f,const Look *p){
    /* Fast approximation for the small LCD. JPEG and web use the full pipeline. */
    for(int y=0;y<80;y++)for(int x=24;x<136;x++){
        int pix=f[y*160+x],r=pix>>11,g=(pix>>6)&31,b=pix&31;
        int mid=(r+2*g+b)/4;
        int offset=(p->brightness>>3)+(((mid-16)*p->contrast)>>7)+((p->fade*(31-mid))>>8);
        r=clip(r+offset+(((r-mid)*p->saturation)>>7)+(p->warmth>>2)+(p->red>>3),31);
        g=clip(g+offset+(((g-mid)*p->saturation)>>7)-(p->tint>>3)+(p->green>>3),31);
        b=clip(b+offset+(((b-mid)*p->saturation)>>7)-(p->warmth>>2)+(p->blue>>3),31);
        f[y*160+x]=(r<<11)|(g<<6)|b;
    }
}
void hm_screen(u16 *f,u32 a,u32 b,u32 c,u32 d){
    int screen=SCREEN,n=active;
    int photo=screen==0x102,custom=photo&&n>=12&&n<12+config.count;
    Film *film=custom?config.list+n-12:0;
    if(custom)preview(f,&film->look);
    ((void(*)(void *,u32,u32,u32,u32))FW_PREVIEW_DRAW)(f,a,b,c,d);
    if(screen==0x101 && notice>0){
        notice--;fill(f,24,29,112,18,0);text(f,31,34,"VIDEO LIGHT OFF",YELLOW);
    }
}
/* The native 0x14444 pass composites the remaining stock icons after preview
   processing. Only add pixels to free rows of the left gutter after that pass. */
static int slot(u16 *f,int height,int prefer){
    int best=-1,best_dist=81,span=0;
    for(int y=0;y<80;y++){
        if(active>=12&&y>=55&&y<=72){span=0;continue;}
        int free=1;
        for(int x=1;x<23;x++)if(f[y*160+x]){free=0;break;}
        span=free?span+1:0;
        if(span>=height+2){
            int start=y-height,dist=start-prefer;
            if(dist<0)dist=-dist;
            if(dist<best_dist){best=start;best_dist=dist;}
        }
    }
    return best;
}
static void lamp(u16 *f,int y){
    static const u8 bolt[11]={0x0e,0x1c,0x38,0x70,0xfe,0x7e,0x0c,0x18,0x30,0x60,0x40};
    int x=state.flash?8:4;
    for(int j=0;j<11;j++)for(int i=0;i<8;i++)
        if(bolt[j]&(128>>i))f[(y+j)*160+x+i]=state.flash==2?0xbdf7:YELLOW;
    if(!state.flash)text(f,14,y+2,"A",0xffff);
    if(state.flash==2)for(int j=0;j<11;j++){
        f[(y+j)*160+6+j]=0;
        f[(y+j)*160+7+j]=0xffff;
    }
}
/* Playback posts 0x27, which goes through 0x15b30 instead of the live
   viewfinder. Draw on the disposable LCD copy after Kodak's icons and
   before its panel transfer. Never change the decoded image or its file.
   The card indicator ends at y=23 on the left. The battery, file type and
   video controls use the right margin or the centre of the frame. */
void hm_playback(u16 *f,u16 *dest,u32 wait,u32 flags){
    if(SCREEN==0x104 && !CARD_OUT){
        volatile u8 *browser=(volatile u8 *)RAM32(0x91a4);
        int type=*(volatile u8 *)(RAM32(0x9b74)+8);
        if((type==1 || type==3) && browser[1] && *(volatile u16 *)(browser+10) && !(browser[4]&12)){
            static const u16 bin[]={0x038,0x1ff,0,0x082,0x0aa,0x0aa,0x0aa,0x0aa,0x082,0x0fe};
            fill(f,0,40,24,36,0);
            for(int j=0;j<10;j++)for(int i=0;i<9;i++)
                if(bin[j]&(1<<i))f[(42+j)*160+8+i]=YELLOW;
            text(f,1,55,"HOLD",0xffff);
            for(int i=0;i<7;i++)fill(f,2,65+i,1+2*(i<4?i:6-i),1,YELLOW);
            text(f,11,65,"2S",0xffff);
        }
    }
#ifdef HM_REMOTE_BENCH
    remote_display(f,dest,wait,flags);
#else
    ((void(*)(u16 *,u16 *,u32,u32))0x153cc)(f,dest,wait,flags);
#endif
}
static int previous=-1,previous_flash=-1;
static u32 changed,flash_changed;
void hm_hud(u16 *f){
    ((void(*)(u16 *))0x14444)(f);
    if(SCREEN!=0x102){previous=-1;return;}
    int row=menu,n=active;
#ifdef HM_REMOTE_CANDIDATE
    drawn_menu=row;
#endif
    if(row>=0 && row<SETTING_ROWS){settings(f,row,0);previous=-1;return;}
    u32 now=NOW();
    int custom=n>=12&&n<12+config.count;
    if(n!=previous){changed=now;previous=n;}
    if(previous_flash!=(int)state.flash){
        flash_changed=previous_flash<0?now-150:now;
        previous_flash=state.flash;
    }
    /* Both supported firmware tables use (0,56) for slots 0x60..0x6a.
       Reserve the same 16x16 square before placing other indicators. */
    if(custom){
        Film *film=config.list+n-12;
        for(int i=0;i<256;i++)f[(56+i/16)*160+(i&15)]=film->icon[i];
    }
    int y=slot(f,11,15);
    if(y>=0)lamp(f,y);
    if(state.raw){
        int pos=slot(f,7,43);
        if(pos>=0)text(f,3,pos,usb_waiting()?"USB":"RAW",0xffff);
    }
    if(custom){
        Film *film=config.list+n-12;
        if(now-changed<160){
            int len=0;
            while(len<18 && film->name[len])len++;
            int x=80-3*len;
            fill(f,x-2,68,6*len+4,11,0);
            char label[19];
            for(int i=0;i<len;i++)label[i]=film->name[i];
            label[len]=0;text(f,x,70,label,0xffff);
        }
    }
    if(now-flash_changed<100){
        fill(f,45,2,70,11,0);text(f,49,4,"FLASH",0xffff);text(f,86,4,flashes[state.flash],YELLOW);
    }
    if(busy){fill(f,53,35,54,12,0);text(f,62,37,"SAVING",YELLOW);}
    if(notice>0){notice--;fill(f,24,29,112,18,0);text(f,31,34,"CHECK CARD / RAW",YELLOW);}
}
