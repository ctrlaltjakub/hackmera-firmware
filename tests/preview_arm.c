#include "playback.h"
static Decoder d;
static Timeline t;
static u16 pixels[VIEW_W*LCD_H];
static int16_t pcm[511];
typedef struct { const u8 *ptr; u32 pos,end; } Memory;
static bool read_bytes(void *f,void *q,u32 n) {
    Memory *m=f;
    if(n>m->end-m->pos) return false;
    bytes(q,m->ptr+m->pos,n); m->pos+=n;
    return true;
}
static bool seek_file(void *f,u32 at) {
    Memory *m=f;
    if(at>m->end) return false;
    m->pos=at;
    return true;
}
u32 exercise_arm(const u8 *source,u32 length) {
    Memory m={source,0,length};
    Stream s={&m,NULL,seek_file,read_bytes};
    if(!timeline_open(&t,s,length) || !timeline_to(&t,479) || timeline_frame(&t,&d,pixels)!=FRAME_DRAWN ||
       timeline_audio(&t,pcm,511)!=511) return 0;
    return fingerprint((u8 *)pixels,sizeof pixels)^fingerprint((u8 *)pcm,sizeof pcm);
}
#ifdef HOST_TEST
#include <stdio.h>
int main(void) {
    static u8 data[2000000];
    FILE *f=fopen("build/MOVI0099.AVI","rb");
    if(!f) return 1;
    u32 n=fread(data,1,sizeof data,f);
    fclose(f);
    u32 hash=exercise_arm(data,n);
    printf("%u\n",hash);
    return !hash;
}
#endif
