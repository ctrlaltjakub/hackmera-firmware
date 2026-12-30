#include "internal.h"

enum { PAGE=POCKET_HEADER };
/* Identify the exact planned image before writing it. A final byte written
 * only after full readback commits the record. Never reuse foreign data. */
static bool verify(Pocket *p,unsigned slot,u8 *dest) {
    u32 length=p->sizes[slot],hash=2166136261u;
    u8 scratch[PAGE];
    for(u32 pos=0;pos<length;) {
        u32 n=length-pos>PAGE?PAGE:length-pos;
        u8 *out=dest?dest+pos:scratch;
        if(!p->io.get(p->io.user,slot,PAGE+pos,out,n)) return false;
        for(u32 i=0;i<n;i++) hash=(hash^out[i])*16777619u;
        if((!pos && read16(out)!=0xd8ff) || (pos+n==length && out[n-1]!=0xd9)) return false;
        pos+=n;
    }
    return hash==p->hashes[slot];
}
static bool blank(Internal io,unsigned slot) {
    u8 page[PAGE];
    for(u32 off=0;off<io.slot_bytes;off+=PAGE) {
        if(!io.get(io.user,slot,off,page,PAGE)) return false;
        for(int i=0;i<PAGE;i++) if(page[i]!=255) return false;
    }
    return true;
}
bool pocket_scan(Pocket *p,Internal io) {
    clear(p,sizeof *p);
    if(!io.get || io.slot_bytes%PAGE || io.slot_bytes<2*PAGE || io.slot_bytes>1024*1024) return false;
    p->io=io;
    for(unsigned i=0;i<2;i++) {
        u8 head[21];
        if(!io.get(io.user,i,0,head,sizeof head)) return false;
        if(!same(head,"HMP1",4)) {
            if(head[0]==255 && blank(io,i)) p->empty|=1u<<i;
            continue;
        }
        if(read32(head+16)!=fingerprint(head,16) || head[20]!=0) continue;
        u32 size=read32(head+8);
        if(size<4 || size>io.slot_bytes-PAGE) continue;
        p->sequence[i]=read32(head+4);
        p->sizes[i]=size;
        p->hashes[i]=read32(head+12);
        if(verify(p,i,NULL)) p->order[p->count++]=i;
    }
    if(p->count==2 && (int32_t)(p->sequence[1]-p->sequence[0])<0)
        p->order[0]=1,p->order[1]=0;
    return true;
}
bool pocket_get(Pocket *p,unsigned item,u8 *jpeg,u32 space) {
    if(item>=p->count || !jpeg) return false;
    unsigned slot=p->order[item];
    return p->sizes[slot]<=space && verify(p,slot,jpeg);
}
bool pocket_add(Pocket *p,const u8 *jpeg,u32 n) {
    Internal io=p->io;
    if(!p->empty || !io.put || !jpeg || n<4 || n>io.slot_bytes-PAGE ||
        read16(jpeg)!=0xd8ff || read16(jpeg+n-2)!=0xd9ff) return false;
    unsigned slot=p->empty&1?0:1;
    p->empty&=~(1u<<slot);
    if(!blank(io,slot)) return false;
    u8 head[20];
    bytes(head,"HMP1",4);
    u32 serial=p->count?p->sequence[p->order[p->count-1]]+1:1;
    store32(head+4,serial);
    store32(head+8,p->sizes[slot]=n);
    store32(head+12,p->hashes[slot]=fingerprint(jpeg,n));
    store32(head+16,fingerprint(head,16));
    if(!io.put(io.user,slot,0,head,sizeof head)) return false;
    for(u32 pos=0;pos<n;pos+=PAGE) {
        if(!io.put(io.user,slot,pos+PAGE,jpeg+pos,n-pos>PAGE?PAGE:n-pos)) return false;
    }
    const u8 commit=0;
    if(!verify(p,slot,NULL) || !io.put(io.user,slot,20,&commit,1)) return false;
    return pocket_scan(p,io) && p->count && p->sequence[p->order[p->count-1]]==serial;
}
bool pocket_delete(Pocket *p,unsigned item) {
    if(item>=p->count || !p->io.clear_slot) return false;
    unsigned slot=p->order[item];
    u8 head[21];
    if(!p->io.get(p->io.user,slot,0,head,sizeof head) || !same(head,"HMP1",4) ||
       read32(head+4)!=p->sequence[slot] || read32(head+8)!=p->sizes[slot] ||
       read32(head+12)!=p->hashes[slot] || read32(head+16)!=fingerprint(head,16) ||
       head[20] || !verify(p,slot,NULL) || !p->io.clear_slot(p->io.user,slot)) return false;
    return pocket_scan(p,p->io) && (p->empty&(1u<<slot));
}
