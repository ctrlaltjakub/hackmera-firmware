#include "playback.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static Decoder d;
static Timeline t;
static u16 pixels[VIEW_W*LCD_H];
static int16_t pcm[509];
static bool read_bytes(void *f,void *p,u32 n) { return fread(p,1,n,f)==n; }
static bool seek_file(void *f,u32 at) { return !fseek(f,(long)at,SEEK_SET); }
static u32 open_source(Stream *f,const char *path) {
    FILE *disk=fopen(path,"rb");
    assert(disk && !fseek(disk,0,SEEK_END));
    long len=ftell(disk);
    assert(len>0 && len<=0x7fffffffl);
    *f=(Stream){disk,NULL,seek_file,read_bytes};
    return len;
}
static void still(const char *p) {
    Stream file;
    u32 n=open_source(&file,p);
    assert(!lcd_jpeg(&d,file,0xfffffff0u,n,pixels));
    assert(!lcd_jpeg(&d,file,0,32,pixels));
    assert(lcd_jpeg(&d,file,0,n,pixels));
    assert(d.w<=VIEW_W && d.h<=LCD_H && d.w>0 && d.h>0);
    assert(!fclose(file.context));
}
static void video(const char *p,bool stock) {
    Stream file;
    u32 n=open_source(&file,p);
    assert(!timeline_open(&t,file,64));
    assert(timeline_open(&t,file,n));
    assert(t.frames==(stock?167u:60u) && t.samples==(stock?80000u:32000u));
    assert(t.pcm && t.rate==30*t.scale);
    u32 stamps[200]={0};
    int16_t samples[80000];
    u32 repeats=0,sound=0;
    for(u32 i=0;i<t.frames;i++) {
        FrameResult event=timeline_frame(&t,&d,pixels);
        assert(event==FRAME_DRAWN || event==FRAME_REPEAT);
        stamps[i]=fingerprint((u8 *)pixels,sizeof pixels);
        if(event==FRAME_REPEAT) {
            assert(i && stamps[i]==stamps[i-1]);
            repeats++;
        }
        int got=timeline_audio(&t,pcm,509);
        assert(got>=0 && got<=509 && sound+got<=t.samples);
        memcpy(samples+sound,pcm,got*sizeof *pcm);
        sound+=got;
    }
    assert(timeline_frame(&t,&d,pixels)==FRAME_DONE);
    assert(stock?repeats>0:repeats==54);
    while(sound<t.samples) {
        int got=timeline_audio(&t,samples+sound,509);
        assert(got>0 && sound+got<=t.samples);
        sound+=got;
    }
    assert(!timeline_audio(&t,pcm,1));
    assert(!timeline_to(&t,0xffffffffu));
    for(int ms=1855;ms>=0;ms-=53) {
        u32 mark=ms*30/1000;
        assert(timeline_to(&t,ms));
        assert(timeline_frame(&t,&d,pixels)==FRAME_DRAWN);
        assert(fingerprint((u8 *)pixels,sizeof pixels)==stamps[mark]);
        assert(t.frame==mark+1);
        assert(timeline_frame(&t,&d,pixels)!=FRAME_FAILED);
        assert(t.frame==mark+2 && fingerprint((u8 *)pixels,sizeof pixels)==stamps[mark+1]);
        assert(timeline_audio(&t,pcm,509)==509 && !memcmp(samples+ms*16,pcm,sizeof pcm));
    }
    assert(!timeline_open(&t,file,t.index+8));
    assert(!fclose(file.context));
    printf("PASS  %s clip, %u frames, %u repeats, %u samples, frame and audio seeking\n",
        stock?"Original":"Generated",stock?167:60,repeats,sound);
}
int main(int argc,char **argv) {
    if(argc>1) {
        video(argv[1],true);
        for(int i=2;i<argc;i++) still(argv[i]);
    } else {
        for(int i=0;i<14;i++) {
            char path[40];
            snprintf(path,sizeof path,"build/PICT%04d.JPG",i);
            still(path);
        }
        video("build/MOVI0099.AVI",false);
    }
    puts("PASS  LCD previews and truncated input handling");
}
