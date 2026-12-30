#include "movie.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static u8 jpeg[1024*1024];
static bool read_bytes(void *f,void *p,u32 n) { return fread(p,1,n,f)==n; }
static bool write_bytes(void *f,const void *p,u32 n) { return fwrite(p,1,n,f)==n; }
static bool seek_file(void *f,u32 at) { return !fseek(f,(long)at,SEEK_SET); }
static u32 still(int index) {
    char name[64];
    snprintf(name,sizeof name,"build/PICT%04d.JPG",index);
    FILE *f=fopen(name,"rb");
    assert(f);
    u32 n=fread(jpeg,1,sizeof jpeg,f);
    assert(n<sizeof jpeg && n>1000);
    fclose(f);
    return n;
}
int main(void) {
    FILE *f=fopen("build/MOVI0099.AVI","w+b");
    assert(f);
    Stream file={f,write_bytes,seek_file,read_bytes};
    Movie m;
    assert(movie_start(&m,file,1440,1080));
    assert(!movie_frame(&m,NULL,0));
    int16_t pcm[16000]={0};
    sfx(SND_KEY,0,pcm,5000);
    for(int i=0;i<60;i++) {
        unsigned n=i%10==0?still(i/10):0;
        assert(movie_frame(&m,jpeg,n));
        if((i+1)%30==0) assert(movie_audio(&m,pcm,16000));
    }
    assert(m.frames==60 && m.samples==32000 && m.chunks==62 && movie_finish(&m));
    assert(!movie_salvage(&m,file,m.position+8+m.chunks*16));
    fclose(f);
    f=fopen("build/cut.avi","w+b");
    assert(f);
    file.context=f;
    assert(movie_start(&m,file,1440,1080));
    u32 n=still(0);
    assert(movie_frame(&m,jpeg,n));
    for(int i=0;i<263;i++) assert(movie_frame(&m,NULL,0));
    u32 tail=m.position;
    assert(movie_frame(&m,jpeg,n));
    assert(movie_salvage(&m,file,tail+73) && m.frames==264 && m.position==tail);
    assert(!movie_finish(&m));
    fclose(f);
    puts("PASS  AVI with repeated frames, PCM audio and interrupted recording recovery");
}
