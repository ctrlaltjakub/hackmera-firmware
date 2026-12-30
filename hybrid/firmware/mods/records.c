/* Pair JPEG-only captures with their rendering settings. Never modify a JPEG. */
#include "mods.h"

typedef struct {
    u32 header,hash,bytes,id;
    u8 mode,flash,raw,large;
    char name[20];
    Look look;
    Extra extra;
    u8 bars,target;
    u16 jpeg_ticks; /* shutter to stock JPEG completion. 10 ms units, 0 unknown */
} Record;
_Static_assert(sizeof(Record)==100,"record format");
static Record shot;
static int ready;
static u32 began;
static int timed;
void record_start(u32 ticks){began=ticks;timed=1;}
/* Keep the first failure visible even if it is the last photo before USB.
   The existing boot report stays intact. No additional write on success. */
static void record_error(const char *step){
    static int reported;
    notice=90;
    if(reported || CARD_OUT)return;
    reported=1;
    log_printf("Capture record failed at %s.\r\n",(u32)step);
#ifdef HM_REMOTE_CANDIDATE
    log_flush(LOG_FOLLOW_UP);
#else
    log_flush();
#endif
}

void record_select(int n,int width){
    ready=0;
    if(n<0 || n>=12+config.count)return;
    shot=(Record){.header=0x31524d48,.mode=n,.id=n,.flash=state.flash,
        .raw=state.raw,.large=width==960,.bars=255,.target=FW_ID_WORD==0xda8e5?8:12};
    if(n>=12){
        const Film *film=&config.list[n-12];
        shot.id=film->id;
        for(int i=0;i<20;i++)shot.name[i]=film->name[i];
        shot.look=film->look;
        shot.extra=grades[n-12];
    }
    ready=1;
}
static int photo_id(const char *path,char *digits){
    static const char pattern[]="C:\\DCIM\\PICT0000.JPG";
    for(int i=0;i<20;i++){
        if(i>=12 && i<16){
            if(path[i]<'0' || path[i]>'9')return 0;
            digits[i-12]=path[i];
        }else if(path[i]!=pattern[i] && !(i>=17 && path[i]==pattern[i]+32))return 0;
    }
    return !path[20];
}

static void raw_name(char *raw,const char *id){
    for(int i=0;i<4;i++)raw[11+i]=id[i];
}

void record_finish(u32 status){
    u32 ticks=timed?NOW()-began:0;
    timed=0;
    if(!ready){if(!status)record_error("selection");return;}
    ready=0;
    if(status || CARD_OUT)return;
    const char *path=(const char *)FW_PHOTO_PATH;
    char out[]="C:\\HMETA\\PICT0000.HMR";
    if(!photo_id(path,out+13)){record_error("path");return;}
    u32 st[16]={0};
    int fd=fw_open(path,O_RDONLY);
    if(fd<0){record_error("JPEG open");return;}
    int bad=((int(*)(int,void*))FW_FSTAT)(fd,st);
    fw_close(fd);
    if(bad || !st[1]){record_error("JPEG size");return;}
    shot.bytes=st[1];
    /* save_raw uses exclusive creation after record_finish. A leftover DNG
       with a reused number belongs to an earlier exposure, never this one. */
    if(shot.raw){
        char raw[]="C:\\RAW\\PICT0000.DNG";
        raw_name(raw,out+13);
        fd=fw_open(raw,O_RDONLY);
        if(fd>=0){fw_close(fd);shot.raw=0;}
    }
    if(ticks<=65535)shot.jpeg_ticks=ticks;
    if(NOW()>500 && RAM32(0x7344)==(shot.target==8?0xffa10:0xffa38)){
        u8 bars=*(volatile u8 *)(RAM32(0x7344)+5);
        if(bars<4)shot.bars=bars;
    }
    shot.hash=hash32(&shot.bytes,sizeof(shot)-8);
    fd=fw_open(out,O_CREATE_TRUNC_RW);
    if(fd<0 && ((int(*)(const char *))FW_MKDIR)("C:\\HMETA")>=0)fd=fw_open(out,O_CREATE_TRUNC_RW);
    if(fd<0){record_error("create");return;}
    int ok=fw_write(fd,&shot,sizeof(shot))==sizeof(shot);
    fw_delay(2);
    if(fw_close(fd)||!ok)record_error("write");
}

#define unlink_file ((int (*)(const char *))FW_UNLINK)

/* An unrelated DNG can have the same number. Require the exact Hackmera
   layout and the recorded width, filter and (for simulations) recipe. */
#if FW_ID_WORD == 0x000DA8E5u
#include "dng_header.h"
static int matches_raw(const char *name,const Record *rec){
    int fd=fw_open(name,O_RDONLY);
    if(fd<0)return 0;
    enum { prefix=DNG_FILM_OFF+150 };
    u8 *head=fw_malloc(prefix);
    u32 st[16]={0};
    int ok=head && !((int(*)(int,void*))FW_FSTAT)(fd,st) &&
        st[1]==DNG_HEADER_LEN+1280*720*2 && fw_read(fd,head,prefix)==prefix;
    fw_close(fd);
    if(!head)return 0;
    for(int i=0;ok && i<DNG_FILM_OFF+10;i++)ok=head[i]==dng_header[i];
    u8 *label=head+DNG_FILM_OFF;
    if(ok)ok=label[10]==(rec->large?'9':'8') && label[11]==(rec->large?'6':'0') &&
        label[14]=='0'+rec->mode/10 && label[15]=='0'+rec->mode%10;
    if(rec->mode>=12){
        for(int i=0;ok && i<19;i++)ok=label[17+i]==(rec->name[i]?rec->name[i]:' ');
        const char digits[]="0123456789abcdef";
        for(int i=0;ok && i<56;i++){
            u8 n=i<16?((const u8 *)&rec->look)[i]:((const u8 *)&rec->extra)[i-16];
            ok=label[37+i*2]==digits[n>>4] && label[38+i*2]==digits[n&15];
        }
    }
    HEAP_FREE(head);
    return ok;
}
#endif

/* Stock code also invokes 0x28a4 when reading a damaged preview. Only
   message 0x5005 (confirmed Delete Current) comes from 0x5e30. The caller
   saved five registers then reserved 28 bytes. Pass its saved LR in r1. */
__attribute__((naked,noinline)) int delete_current(const char *path){
    __asm__ volatile ("ldr r1,[sp,#44]\nb delete_selected\n");
}

__attribute__((used,noinline)) static int delete_selected(const char *path,u32 caller){
    if(caller!=0x5e34)return unlink_file(path);
    char meta[]="C:\\HMETA\\PICT0000.HMR";
    if(!photo_id(path,meta+13))return unlink_file(path); /* Includes movies. */
    Record rec;
    u32 st[16]={0};
    int fd=fw_open(path,O_RDONLY);
    if(fd<0)return unlink_file(path);
    int stat_ok=!((int(*)(int,void*))FW_FSTAT)(fd,st);
    fw_close(fd);
    /* Kodak refreshes playback and commits the directory after we return.
       No other file is touched unless the selected JPEG was deleted. */
    int result=unlink_file(path);
    if(result || !stat_ok || !st[1] || CARD_OUT || !hm_read(meta,&rec,sizeof(rec)) ||
       rec.header!=0x31524d48 || rec.hash!=hash32(&rec.bytes,sizeof(rec)-8) ||
       rec.bytes!=st[1] || rec.mode>=28 || rec.raw>1 || rec.large>1 ||
       rec.target!=(FW_ID_WORD==0xda8e5?8:12))return result;
#if FW_ID_WORD == 0x000DA8E5u
    if(rec.raw){
        char raw[]="C:\\RAW\\PICT0000.DNG";
        raw_name(raw,meta+13);
        if(matches_raw(raw,&rec) && !CARD_OUT && unlink_file(raw)<0)notice=90;
    }
#endif
    if(!CARD_OUT && unlink_file(meta)<0)notice=90;
    return result;
}
