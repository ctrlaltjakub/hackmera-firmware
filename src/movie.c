#include "movie.h"

static void label(u8 *p,const char *name,u32 size) {
    bytes(p,name,4);
    store32(p+4,size);
}
static bool header(Movie *m,bool done) {
    u8 h[AVI_START]={0};
    label(h,"RIFF",done?m->position+m->chunks*16:0);
    bytes(h+8,"AVI ",4);
    label(h+12,"LIST",292);
    bytes(h+20,"hdrl",4);
    label(h+24,"avih",56);
    store32(h+32,33333);
    store32(h+36,m->peak*30+32000);
    store32(h+44,done?0x110:0x100);
    store32(h+48,m->frames);
    store32(h+56,2); store32(h+60,m->peak);
    store32(h+64,m->width); store32(h+68,m->height);
    label(h+88,"LIST",116);
    bytes(h+96,"strl",4);
    label(h+100,"strh",56);
    bytes(h+108,"vidsMJPG",8);
    store32(h+128,1); store32(h+132,30);
    store32(h+140,m->frames);
    store32(h+144,m->peak);
    store32(h+148,0xffffffff);
    store16(h+160,m->width); store16(h+162,m->height);
    label(h+164,"strf",40);
    store32(h+172,40); store32(h+176,m->width); store32(h+180,m->height);
    store16(h+184,1); store16(h+186,24);
    bytes(h+188,"MJPG",4); store32(h+192,m->width*m->height*3);
    label(h+212,"LIST",92); bytes(h+220,"strl",4);
    label(h+224,"strh",56); bytes(h+232,"auds",4);
    store32(h+252,2); store32(h+256,32000); store32(h+264,m->samples);
    store32(h+268,32000); store32(h+272,0xffffffff); store32(h+276,2);
    label(h+288,"strf",16);
    store16(h+296,1); store16(h+298,1); store32(h+300,16000);
    store32(h+304,32000); store16(h+308,2); store16(h+310,16);
    label(h+312,"JUNK",180);
    bytes(h+320,"Hackmera AVI 1",14);
    label(h+500,"LIST",m->position-508); bytes(h+508,"movi",4);
    return m->file.seek(m->file.context,0) && m->file.write(m->file.context,h,sizeof h);
}
static bool dimensions(int w,int h) { return w>0 && w<=1440 && h>0 && h<=1080 && !(w%2 || h%2); }
bool movie_start(Movie *m,Stream file,int w,int h) {
    if(!dimensions(w,h) || !file.read || !file.write || !file.seek) return false;
    *m=(Movie){.file=file,.position=AVI_START,.width=w,.height=h};
    m->failed=!header(m,false);
    return !m->failed;
}
static bool packet(Movie *m,const void *data,u32 len,bool sound) {
    u8 head[8];
    if(m->failed || m->stopped || len>MAX_PACKET || m->chunks>=1000000 ||
       m->position+8+len+(len&1)>AVI_LIMIT) return false;
    label(head,sound?"01wb":"00dc",len);
    Stream f=m->file;
    if(!f.write(f.context,head,8) || (len && !f.write(f.context,data,len)) ||
        ((len&1) && !f.write(f.context,"",1))) {
        m->failed=true;
        return false;
    }
    m->position+=8+len+(len&1);
    m->chunks++;
    if(sound) m->samples+=len/2;
    else {
        m->frames++;
        if(len>m->peak) m->peak=len;
    }
    return true;
}
bool movie_frame(Movie *m,const u8 *jpeg,u32 n) {
    if(!n) return m->frames && packet(m,NULL,0,false);
    if(!jpeg || n<4 || n>MAX_PACKET || read16(jpeg)!=0xd8ff || read16(jpeg+n-2)!=0xd9ff) return false;
    return packet(m,jpeg,n,false);
}
bool movie_audio(Movie *m,const int16_t *s,u32 n) {
    return n && s && n<=16000 && packet(m,s,n*2,true);
}
/* Rebuild the AVI index from committed chunk boundaries. RAM use does not
 * grow with duration. A partially written tail is never indexed. */
static bool scan(Movie *m,u32 size,bool repair) {
    Stream f=m->file;
    u8 entry[16],index[4096];
    u32 pos=AVI_START,frames=0,samples=0,peak=0,chunks=0,buffered=0;
    while(pos+8<=size && chunks<1000000) {
        if(!f.seek(f.context,pos) || !f.read(f.context,entry,8)) return false;
        u32 n=read32(entry+4);
        if(n>MAX_PACKET || n+(n&1)>size-pos-8) break;
        bool video=same(entry,"00dc",4);
        if(video) {
            if(!n && !frames) break;
            if(repair && n) {
                u8 check[2];
                if(n<4 || !f.read(f.context,check,2) || read16(check)!=0xd8ff ||
                   !f.seek(f.context,pos+6+n) || !f.read(f.context,check,2) || read16(check)!=0xd9ff) break;
            }
            frames++;
            if(n>peak) peak=n;
        } else if(same(entry,"01wb",4) && n && n<=32000 && !(n&1)) samples+=n/2;
        else break;
        if(!repair) {
            store32(entry+4,video && n?16:0);
            store32(entry+8,pos-508); store32(entry+12,n);
            bytes(index+buffered,entry,16);
            buffered+=16;
            if(buffered==sizeof index) {
                if(!f.seek(f.context,size+8+chunks*16+16-buffered) ||
                   !f.write(f.context,index,buffered)) return false;
                buffered=0;
            }
        }
        chunks++;
        pos+=8+n+(n&1);
    }
    if(!frames) return false;
    if(repair) {
        m->frames=frames; m->samples=samples; m->peak=peak; m->chunks=chunks; m->position=pos;
        return true;
    }
    if(chunks!=m->chunks || pos!=m->position || frames!=m->frames || samples!=m->samples) return false;
    return !buffered || (f.seek(f.context,size+8+chunks*16-buffered) && f.write(f.context,index,buffered));
}
bool movie_finish(Movie *m) {
    if(m->failed || m->stopped || !m->frames) return false;
    m->stopped=true;
    Stream f=m->file;
    u8 h[8];
    label(h,"idx1",16*m->chunks);
    return f.seek(f.context,m->position) && f.write(f.context,h,8) &&
           scan(m,m->position,false) && header(m,true);
}
bool movie_salvage(Movie *m,Stream file,u32 size) {
    u8 h[AVI_START];
    if(size<AVI_START || size>AVI_LIMIT+16000008 || !file.seek(file.context,0) ||
       !file.read(file.context,h,AVI_START) || !same(h,"RIFF",4) || read32(h+4) ||
       !same(h+8,"AVI ",4) || !same(h+320,"Hackmera AVI 1",14) || !same(h+508,"movi",4) ||
       !dimensions(read32(h+64),read32(h+68))) return false;
    *m=(Movie){.file=file,.width=read32(h+64),.height=read32(h+68)};
    return scan(m,size,true) && movie_finish(m);
}
