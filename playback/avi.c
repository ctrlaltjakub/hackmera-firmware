#include "playback.h"

/* Use the index for cadence. Old cameras pad chunks to sector boundaries
 * and can reference a single JPEG multiple times in the index. */
static bool read_at(Timeline *t,u32 offset,void *out,u32 n) {
    Stream f=t->file;
    return offset<=t->total && n<=t->total-offset && f.seek(f.context,offset) && f.read(f.context,out,n);
}
static bool headers(Timeline *t,u32 pos,u32 stop,int depth) {
    u8 h[40];
    if(depth>3 || pos>stop) return false;
    bool audio=false,video=false;
    while(stop-pos>=8) {
        if(!read_at(t,pos,h,8)) return false;
        u32 n=read32(h+4);
        pos+=8;
        if(n>stop-pos || (n&1)>stop-pos-n) return false;
        if(same(h,"LIST",4)) {
            if(n<4 || !read_at(t,pos,h+8,4)) return false;
            if(same(h+8,"movi",4) && !depth && !t->movi) {
                t->movi=pos; t->end=pos+n;
            } else if((same(h+8,"hdrl",4) || same(h+8,"strl",4)) && !headers(t,pos+4,pos+n,depth+1)) return false;
        } else if(same(h,"strh",4)) {
            if(n<32 || !read_at(t,pos,h,32)) return false;
            video=same(h,"vids",4); audio=same(h,"auds",4);
            if(video) { t->scale=read32(h+20); t->rate=read32(h+24); }
        } else if(same(h,"strf",4)) {
            if(audio) {
                if(n<16 || !read_at(t,pos,h,16)) return false;
                t->pcm=read16(h)==1 && read16(h+2)==1 && read32(h+4)==16000 && read16(h+14)==16;
            }
            if(video && (n<20 || !read_at(t,pos,h,20) || !same(h+16,"MJPG",4))) return false;
        } else if(same(h,"idx1",4) && !depth) {
            if(n%16 || n>16000000 || t->entries || !t->movi) return false;
            t->index=pos; t->entries=n/16;
            return true;
        }
        pos+=n+(n&1);
    }
    return true;
}
typedef struct { u32 pos,size;bool audio; } Chunk;
static bool next(Timeline *t,u32 at,Chunk *c) {
    if(at>=t->entries) return false;
    u32 start=at&~63u;
    if(t->cache_base!=start) {
        u32 n=t->entries-start;
        if(!read_at(t,t->index+start*16,t->cache,(n<64?n:64)*16)) return false;
        t->cache_base=start;
    }
    const u8 *p=t->cache+(at-start)*16;
    c->audio=same(p,"01wb",4);
    if(!c->audio && !same(p,"00dc",4) && !same(p,"00db",4)) return false;
    c->size=read32(p+12);
    if(c->size>MAX_PACKET || (c->audio && (c->size&1))) return false;
    if(!c->size) { c->pos=0; return true; }
    u32 off=read32(p+8);
    if(!t->store_origin) {
        t->base=off>=t->movi+4?0:t->movi;
        t->store_origin=true;
    }
    if(off>t->end-t->base || off+t->base<t->movi+4 || t->end-(off+t->base)<8) return false;
    c->pos=off+t->base+8;
    return c->size<=t->end-c->pos;
}
bool timeline_open(Timeline *t,Stream file,u32 size) {
    if(!t || !file.read || !file.seek || size<64 || size>0x7fffffffu) return false;
    *t=(Timeline){.total=size,.file=file,.cache_base=0xffffffffu};
    u8 header[12];
    if(!read_at(t,0,header,12) || !same(header,"RIFF",4) || !same(header+8,"AVI ",4) ||
       !headers(t,12,size,0) || !t->index || !t->movi || !t->scale || t->scale>1000000 ||
       t->rate<t->scale || t->rate>120*t->scale) return false;
    for(u32 i=0;i<t->entries;i++) {
        Chunk c;
        if(!next(t,i,&c)) return false;
        if(c.audio) {
            if(c.size/2>0x7fffffffu-t->samples) return false;
            t->samples+=c.size/2;
        } else {
            if(!c.size && !t->frames) return false;
            ++t->frames;
        }
    }
    return t->frames>0;
}
FrameResult timeline_frame(Timeline *t,Decoder *d,u16 *view) {
    while(t->video_next<t->entries) {
        Chunk c;
        if(!next(t,t->video_next++,&c)) return FRAME_FAILED;
        if(c.audio) continue;
        t->frame++;
        /* A seek may land on a zero-length repeat. Redraw its source once,
         * then consume subsequent entries at the requested time. */
        if(!c.size && !t->previous && !next(t,t->anchor,&c)) return FRAME_FAILED;
        if(!c.size || c.pos==t->previous) return FRAME_REPEAT;
        if(!lcd_jpeg(d,t->file,c.pos,c.size,view)) return FRAME_FAILED;
        t->previous=c.pos;
        return FRAME_DRAWN;
    }
    return FRAME_DONE;
}
int timeline_audio(Timeline *t,int16_t *samples,int capacity) {
    if(!t->pcm || capacity<1 || capacity>32768) return 0;
    int total=0;
    while(total<capacity) {
        if(!t->remaining) {
            if(t->audio_next>=t->entries) break;
            Chunk c;
            if(!next(t,t->audio_next++,&c)) return -1;
            if(!c.audio || !c.size) continue;
            t->audio_pos=c.pos;
            t->remaining=c.size;
        }
        u32 n=2u*(capacity-total);
        if(n>t->remaining) n=t->remaining;
        if(!read_at(t,t->audio_pos,samples+total,n)) return -1;
        t->audio_pos+=n; t->remaining-=n; total+=n/2;
    }
    return total;
}
bool timeline_to(Timeline *t,u32 ms) {
    if(!t->scale || !t->frames || ms>36000000) return false;
    uint64_t mark=(uint64_t)ms*t->rate/(1000*t->scale);
    if(mark>=t->frames) return false;
    u32 samples=ms*16,frames=0;
    t->previous=0; t->video_next=0; t->audio_next=t->entries; t->remaining=0;
    for(u32 i=0;i<t->entries;i++) {
        Chunk c;
        if(!next(t,i,&c)) return false;
        if(c.audio) {
            if(t->audio_next!=t->entries || t->remaining) continue;
            if(samples<c.size/2) {
                t->audio_next=i+1; t->remaining=c.size-2*samples;
                t->audio_pos=c.pos+2*samples;
            } else samples-=c.size/2;
        } else {
            if(frames<=mark && c.size) t->anchor=i;
            if(frames==mark) { t->video_next=i; t->frame=frames; }
            ++frames;
        }
    }
    return true;
}
