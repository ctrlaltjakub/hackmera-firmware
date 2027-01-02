/* Hackmera SD extension. Native mode numbers never exceed 11. */
#include "mods.h"

extern int hm_config(void);
extern int hm_board_matches(void);
extern void hm_load(void);
static volatile int menu_on_entry;
volatile int menu=-1;
static int receive(void *q,u32 *msg,void *data,int size);
static void select_film(int n){
    active=n;
    MODE=n<12?n:0;
    state.id=n<12?(u32)n:config.list[n-12].id;
    ((void(*)(int))FW_SETTER)(MODE<4?MODE:0);
}
static void enter(void){
    menu=menu_on_entry?0:-1;
    menu_on_entry=0;
    select_film(active);
}
static void move(int direction){
    if(busy)return;
    int n=active,end=12+config.count;
    do{
        n+=direction;
        if(n<0)n=end-1;
        if(n==end)n=0;
    }while(n<12 && !(config.mask&(1<<n)));
    select_film(n);
    if(state.remember) hm_store();
}
static void down(void){move(-1);}
static void up(void){move(1);}

int hm_flash(const volatile u8 *dark) {
    return state.flash==1 || (!state.flash && *dark);
}
static int decide(const volatile u8 *dark) {return busy?0:hm_flash(dark);}
static void finish(u32 status,u32 file){
    busy=1;
    ((void(*)(u32,u32))FW_PHOTO_FINISH)(status,file);
    if(!CARD_OUT)boot_report();
    record_finish(status);
    detail_release(status);
    raw_probe_finish(status);
    hm_commit();
    usb_saved();
    busy=0;
}
static int capture(u8 *buf,int w,int h){
    int n=active;
    if(w==800 && h==600 && buf){
        u8 *larger=detail_buffer(buf);
        int from_raw=larger!=0;
        if(larger){buf=larger;w=960;h=720;}
        else from_raw=raw_develop(buf,w,h);
        record_select(n,w);
        if(n>=12 && n<12+config.count) hm_grade(buf,w,h,&config.list[n-12].look,&grades[n-12]);
        else if(from_raw){
            if(n>=1&&n<=3){
                static const Look base[3]={{.warmth=16,.size=1},{.warmth=-16,.size=1},{.saturation=-100,.size=1}};
                hm_apply(buf,w,h,&base[n-1]);
            }else if(n>=8 && n<=11){
                static const u8 t[4][3]={{76,85,255},{27,255,108},{207,55,158},{206,118,128}};
                const u8 *tone=t[n-8];
                for(int y=0;y<h;y+=2)for(int x=0;x<w;x+=2){
                    u8 *p=buf+(y/2)*3*w+x;
                    int bright=p[0]+p[1]+p[2*w]+p[2*w+1]>=496;
                    p[0]=p[1]=p[2*w]=p[2*w+1]=bright?tone[0]:0;
                    p[w]=bright?tone[1]:128;p[w+1]=bright?tone[2]:128;
                }
            }
        }
        raw_graded();
    }
    return ((int(*)(u8*,int,int))FW_STOCK_OVERLAY)(buf,w,h);
}

/* The stock photo routine has already filled its 360 x 24 mask with the
   current date and clock. Select its wide layout only for a stamped still.
   Use even coordinates so shared chroma never crosses a row boundary.
   The original call site still decides whether to stamp at all. */
static int stamp_photo(u8 *buf,int format,int layout,u32 w,u32 h){
    if(stamp_mode()!=2 || !buf || layout!=2 || (format!=0x10 && format!=0x11) ||
       !((w==800 && h==600) || (w==960 && h==720)))
        return ((int(*)(u8*,int,int,u32,u32))0xe14c)(buf,format,layout,w,h);
    typedef int (*Draw)(u8*,u32,u32,u32,u32,u32,u32,u32);
    u32 ink=format==0x11?0xdb27:0xff80;
    u32 x=w-360,y=h==720?664:552;
    return ((Draw)0xd4e8)(buf,ink,x|(y<<16),w|(h<<16),0,24u<<16,0x20,format&15);
}

enum { HOLD_PLAY=0x70e1, HOLD_UP=0x70e2 };
static void post(u32 queue,u32 code){
    ((int(*)(u32,u32,u32,u32,u32))0x25990)(queue,code,0,0,0);
}
__attribute__((used,noinline)) static void held_play(u32 queue,u32 screen){
    if(screen==0x102 || screen==0x10d || screen==0x101)post(queue,HOLD_PLAY);
}
/* Only the unused hold branch reaches here. Return to the original key-counter
   reset, keeping the native stack and the gallery delete branch intact. */
__attribute__((naked,noinline)) static void held(void){
    __asm__ volatile ("bl held_play\nmov ip,#0x7900\nadd pc,ip,#0xec\n");
}
static int held_up(void){
    int blocked=((int(*)(void))(FW_ID_WORD==0xda8e5?0x60690:0x60a10))();
#ifdef HM_REMOTE_CANDIDATE
    if(!blocked && SCREEN==0x10d)remote_arm();
#endif
    if(!blocked && SCREEN==0x102)post(RAM32(RAM32(0x735c)),HOLD_UP);
    return blocked;
}

static void change_row(int at,int d,int direct){
    int row=row_id(at);
#ifdef HM_REMOTE_CANDIDATE
    if(!can_edit_row(row))return;
#else
    if(((row==1 || row==9) && !raw_probe_hooked()) ||
       (row==4 && RAM32(0x61bc)!=0xe3a00001))return;
#endif
    if(row==10){
        int next=(stamp_mode()+1)%3;
        state.stamp=next+2;
        DATE_ENABLED=next!=0;
    }
    if(row==9)state.detail=!state.detail;
    if(row==0)state.start=(state.start+d+3)%3;
    if(row==1){
        int mode=direct?!state.raw:((usb_waiting()?2:state.raw)+d+3)%3;
        state.raw=mode!=0;
        raw_probe_set(state.raw);
        usb_arm(mode==2);
    }
    if(row==2)state.flash=(state.flash+d+3)%3;
    if(row==3)state.remember=!state.remember;
    if(row>=4 && row<=8){
        state.sounds^=1u<<(row-4);hm_sound();
    }
    /* Both views commit on Play, before the next button, shutdown or USB
       handoff. Never postpone a write until the card might be host-owned. */
    hm_store();
}
static void close_menu(void){menu=-1;}
int handle(u32 *msg,int screen){
#ifdef HM_REMOTE_BENCH
    extern int remote_input(u32 *);
    if(remote_input(msg))return 1;
#endif
    u32 k=*msg;
    int route=boot_choice(msg,screen);
    if(route>=0)return route;
    boot_input(k,screen);
    if(screen==0x10d && k==HOLD_PLAY){
        /* Enter Photo through the same screen transition as the first home item. */
        *(volatile u8 *)(RAM32(0x25058)+1)=1;
        menu_on_entry=1;*msg=0x7001;return 0;
    }
    if(screen==0x101 && k==HOLD_PLAY) {
#ifdef HM_TEST_VIDEO_LIGHT
        state.video=(state.video+1)%3;
        LIGHT(state.video==1 || (!state.video && *(volatile u8*)RAM32(0x1e184)),2);
#else
        notice=60;  /* sustained lamp operation needs physical qualification */
#endif
        return 1;
    }
    if(screen!=0x102)return 0;
    if(k==HOLD_PLAY || k==HOLD_UP){
        if(busy || *(volatile u8*)FW_PHOTO_BUSY)return 1;
        if(menu>=0)close_menu();
        else if(k==HOLD_UP)menu=0;
        else {state.flash=(state.flash+1)%3;hm_store();}
        return 1;
    }
    if(menu<0)return 0;
    if(k==0x7003 || k==0x7002){
        int next=menu+(k==0x7003?-1:1);
        menu=next<0?SETTING_ROWS-1:next==SETTING_ROWS?0:next;
        return 1;
    }
    if(k==0x7061){
#ifdef HM_REMOTE_CANDIDATE
        /* USB Shot can only arm with the cable disconnected. While
           mirroring, the two persistent photo formats are the choices. */
        change_row(menu,1,remote_mirroring());
#else
        change_row(menu,1,0);
#endif
        return 1;
    }
    if(k==0x7001){close_menu();return 1;}
    if(k==0x7063 || k==0x7006 || k==0x5014)close_menu();
    return 0;
}
static int receive(void *q,u32 *msg,void *data,int size){
    for(;;){
        int r=((int(*)(void*,u32*,void*,int))FW_RECEIVE)(q,msg,data,size);
        if(r==-1 || !handle(msg,SCREEN))return r;
    }
}

/* The stock Date & Time renderer is hard-coded for six clock rows and
   one Format page. Keep those draw paths exactly seven items long. Only
   expand the range used by the stock cursor after drawing the current page. */
static const u8 items[19]={0x90,0x91,0x8d,0x8e,0x8f,0x92,
    0xe0,0xe1,0xe2,0xe3,0xe4,0xe5,0xe6,0xe7,0xe8,0xe9,0xea,0x38,0};
static void date_page(u32 screen,u16 *label,u8 *cursor){
    volatile u8 *count=(volatile u8 *)(RAM32(0x16ff0)+1);
    u32 ui=RAM32(0x16ff4);
    u32 *buf=(u32*)RAM32(ui+0x18);
    u8 at=*cursor;
    if(at>=18){*cursor=0;at=0;}
    *count=7;
    u16 *frame=(u16*)(buf[0]+buf[1]);
    if(at>=6 && at<17){
        date_settings(frame,at-6);
    }else{
        u8 format=6;
        ((void(*)(u32,u16*,u8*))0x17404)(screen,label,at==17?&format:cursor);
    }
    date_scrollbar(frame,at);
    *count=18;
}
static u32 date_ok(u16 *item,u32 phase,u32 arg,u32 extra){
    int id=item[7];
    if(id>=0xe0 && id<=0xea && phase==1){
        change_row(id-0xe0,1,1);
        return 0xff;
    }
    u32 result=((u32(*)(u16*,u32,u32,u32))0x19270)(item,phase,arg,extra);
    /* Native Photo Date remains available. Keep the two menus in step. */
    if(id==0x90 && phase==1){
        state.stamp=2+stamp_mode();
        hm_store();
    }
    return result;
}
static int install(int apply){
    /* All-or-nothing validation before any stock code is changed. */
#define CALL(a,w,target) do {if(RAM32(a)!=(u32)(w))return 0;if(apply)RAM32(a)=branch(a,(u32)target);}while(0)
    u32 original=FW_ID_WORD==0xda8e5?0xffcba:0xffce2;
    if(RAM32(0x1a56c)!=original || RAM32(0x178b0)!=original ||
       RAM32(0x16ff0)!=(FW_ID_WORD==0xda8e5?0x110244:0x10ff44) ||
       RAM32(0x16ff4)!=RAM32(0x16ff0)-32)return 0;
    for(int i=0;i<7;i++)if(*(volatile u8*)(original+i)!=items[i==6?17:i])return 0;
    if(RAM32(0x1f89c)!=0x11089c || RAM32(0x1f080)!=0xe5d00052)return 0;
    CALL(0x17a50,0xebfffe6b,date_page);
    CALL(0x1a028,0xebfff4f5,date_page);
    CALL(0x1a2f8,0xebfffbdc,date_ok);
    if(apply)RAM32(0x1a56c)=(u32)items;
    /* The return address used by the delete handler depends on the native
       stack layout. Check both the prologue and the 0x5005 dispatch. */
    if(RAM32(0x28a4)!=0xe92d40f0 || RAM32(0x28a8)!=0xe24dd01c ||
       RAM32(0x5e30)!=branch(0x5e30,0x28a4) ||
       RAM32(0x91a4)!=(FW_ID_WORD==0xda8e5?0x10cee8:0x10cbe8))return 0;
    CALL(0x28f0,branch(0x28f0,FW_UNLINK),delete_current);
    CALL(FW_PHOTO_FILM_ENTRY_CALL,FW_WORD_PHOTO_FILM_ENTRY_CALL,enter);
    CALL(FW_FILM_DOWN_CALL,FW_WORD_FILM_DOWN_CALL,down);
    CALL(FW_FILM_UP_CALL,FW_WORD_FILM_UP_CALL,up);
    CALL(FW_CAPTURE_OVERLAY_CALL,FW_WORD_CAPTURE_OVERLAY_CALL,capture);
    if(RAM32(0xd4e8)!=0xe92d000f || RAM32(0x6e0f0)!=branch(0x6e0f0,0xdbf0))return 0;
    CALL(0x6e11c,branch(0x6e11c,0xe14c),stamp_photo);
    CALL(FW_PHOTO_FINISH_CALL,FW_WORD_PHOTO_FINISH_CALL,finish);
    CALL(FW_FLASH_READ_1,0xe5d00000,decide);
    CALL(FW_FLASH_READ_2,0xe5d00000,decide);
    if(RAM32(0x9b74)!=(FW_ID_WORD==0xda8e5?0x10d100:0x10ce00))return 0;
    CALL(0x15bc0,branch(0x15bc0,0x153cc),hm_playback);
    CALL(0x162f8,0xebfff851,hm_hud);
    CALL(FW_PREVIEW_DRAW_CALL,FW_WORD_PREVIEW_DRAW_CALL,hm_screen);
    CALL(FW_RECEIVE_CALL,FW_WORD_RECEIVE_CALL,receive);
    if(RAM32(0x25058)!=0xffd00 || RAM32(0x735c)!=0x110e48)return 0;
    CALL(0x252b4,0xebfff387,boot_card);
    CALL(0x2511c,0xeb000248,receive);
    CALL(0x1c518,0xeb002549,receive);
#ifdef HM_REMOTE_CANDIDATE
    /* Playback has a separate input loop. Only the same verified UI
       receive call can consume the pending gesture on that screen. */
    CALL(0xaecc,branch(0xaecc,FW_RECEIVE),receive);
    /* Only the successful JPEG/movie thumbnail path, before its label. */
    CALL(0xa580,branch(0xa580,0x9a3c),hm_thumbnail);
    /* A short header read or failed decode is not consent to delete.
       Preserve v008's close and cleanup, skip the five automatic Delete
       Current calls and post Back instead of stepping to another file.
       Stepping would retry forever if the only file were damaged. */
    static const u16 failed[]={0xa350,0xa3e0,0xa46c,0xa4dc,0xa620};
    if(RAM32(0xa778)!=0x7005 || RAM32(0xa77c)!=0x7004)return 0;
    for(unsigned i=0;i<sizeof(failed)/sizeof(*failed);i++){
        u32 pc=failed[i];
        if(RAM32(pc)!=branch(pc,0x28a4))return 0;
        if(apply)RAM32(pc)=0xe1a00000; /* mov r0,r0 */
    }
    if(apply)RAM32(0xa778)=RAM32(0xa77c)=0x7063;
#endif
    if(FW_ID_WORD==0xda8e5){CALL(0x7a20,0xebfffccd,usb_detect);}
    CALL(0x7828,FW_ID_WORD==0xda8e5?0xeb016398:0xeb016478,held_up);
    CALL(0x7984,0xea000018,held);
    return 1;
#undef CALL
}
/* The mount task sets its drive byte at 0x3068, calls us at 0x3070 and
   only posts 0x5013 to the UI at 0x3148. CARD_OUT can still be stale here.
   Read the geometry of the mounted drive without scanning the FAT. */
#ifndef HM_REMOTE_CANDIDATE
static inline
#endif
int hm_mounted(void){
    u32 fn=FW_CARD_GEOMETRY,table=RAM32(fn+0x6c);
    u32 mounted=RAM32(0x31ac);
    if(mounted!=(FW_ID_WORD==0xda8e5?0x10b4e7:0x10b1e7) || *(volatile u8*)mounted!=2 ||
       RAM32(fn)!=0xe083c203 || RAM32(fn+0x68)!=0xe8bd8010 ||
       table!=(FW_ID_WORD==0xda8e5?0x1a8bdc:0x1a88dc))return 0;
    u32 drive=RAM32(table+2*0x110+0x108);
    return drive==(FW_ID_WORD==0xda8e5?0x1a89fc:0x1a86fc) && *(volatile u8*)drive==2;
}
static void log_volume(void){
    if(!hm_mounted())return;
    u32 fn=FW_CARD_GEOMETRY;
    u32 count=0,sectors=0,bytes=0;
    ((void(*)(u32*,u32*,u32*,int))fn)(&count,&sectors,&bytes,2);
    if(bytes!=512 || !count || count>0x0ffffff5 || !sectors ||
       sectors>128 || (sectors&(sectors-1)))return;
    log_printf("Volume %d clusters of %d bytes.\r\n",count,sectors*bytes);
}
int main(u32 base){
    if(!FW_IS_TARGET() || !hm_board_matches())return 0;
#if !defined(HM_REMOTE_BENCH) || defined(HM_REMOTE_CANDIDATE)
    /* Evaluate recovery before any optional allocation or USB changes. */
    if(restore_apply())return 0;
#endif
#ifdef HM_REMOTE_BENCH
#ifdef HM_REMOTE_CANDIDATE
    _Static_assert(sizeof(Config)%_Alignof(union GradeWork)==0,"aligned grade workspace");
    /* Move the RAW diagnostic ring to its own space after the grading
       scratchpad. Never overlap it with image processing. */
    remote_settings=fw_malloc(sizeof(Config)+sizeof(union GradeWork)+HM_NOTES*HM_NOTE_BYTES);
    if(remote_settings) hm_grade_workspace=(union GradeWork *)(remote_settings+1);
#else
    remote_settings=fw_malloc(sizeof(Config));
#endif
    if(!remote_settings)return 0;
#endif
    log_printf("Hackmera %s %s at %08x\r\n",(u32)CEX_VERSION,(u32)FW_BUILD_NAME,base);
#ifdef HM_REMOTE_CANDIDATE
    enum LogReport report=LOG_REFUSED;
#endif
    if(!hm_config())log_printf("HACKMERA.DAT invalid or missing. Stock mode.\r\n");
    else if(!install(0) || RAM32(0x6514)!=0x10d)log_printf("Unexpected firmware. Stock mode.\r\n");
    else{
#ifdef HM_MIRROR_LAB
        extern void mirror_install(void);
        mirror_install();
#endif
        hm_load();
        install(1);
        raw_probe_apply();
        detail_install();
        hm_boot();
        link_prepare();
#ifdef HM_REMOTE_BENCH
        remote_prepare();
#endif
        log_printf("Photo stamp %d.\r\n",stamp_mode());
        log_volume();
        /* Only acknowledge the exact settings that passed validation and loaded. */
        log_printf("Applied config %08x.\r\n",config.hash);
        log_printf("Sensor family %s. Deferred power sound %d.\r\n",(u32)(FW_ID_WORD==0xda8e5?"SP140A":"OV9732"),RAM32(0x61bc)==0xe3a00001);
        log_printf("Ready. Films %d. RAW support %d. Startup %d.\r\n",config.count,raw_probe_hooked(),state.start);
#ifdef HM_REMOTE_CANDIDATE
        report=LOG_STARTED;
#endif
    }
#ifdef HM_REMOTE_CANDIDATE
    log_flush(report);
#else
    log_flush();
#endif
    hm_commit();
    return 0;
}
