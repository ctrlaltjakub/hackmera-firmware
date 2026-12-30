#include "usb.h"

enum { DESC_DEVICE=1,DESC_CONFIG=2,DESC_STRING=3,DESC_QUALIFIER=6,DESC_OTHER=7 };
enum { CLEAR_FEATURE=1,SET_FEATURE=3,SET_ADDRESS=5,GET_DESCRIPTOR=6,GET_CONFIG=8,SET_CONFIG=9,GET_INTERFACE=10,SET_INTERFACE=11 };
enum { REPLY_MAX=192,IN=0x81,OUT=2,VIDEO_EP=0x85 };

static void reset_video(Usb *u) {
    u->alt=u->error=u->frame_id=0;
    u->frame=NULL;
    u->sent=u->length=0;
    u->committed=u->loss=false;
}
void usb_reset(Usb *u,bool fast) {
    usb_discard(u);
    remote_reset(u->remote);
    u->fast=fast;
    u->address=u->configuration=0;
    reset_video(u);
    disk_reset(&u->disk,true);
    u->disk.packet=fast?512:64;
}
bool usb_begin(Usb *u,Camera *c,Volume *v,UsbIdentity id,bool fast) {
    if(!u || !c || !id.vendor || !id.product || id.power_2ma>250 || !c->attached ||
       (c->remote?(v || c->mode!=MENU):(c->mode!=USB_CARD && c->mode!=USB_WEBCAM))) return false;
    bool webcam=c->mode==USB_WEBCAM;
    if(webcam && (v || !c->sensor_ready || c->card)) return false;
    clear(u,sizeof *u);
    u->webcam=webcam;
    u->id=id;
    u->camera=c;
    if(!c->remote && !webcam && (!c->card || !disk_attach(&u->disk,v,fast?512:64))) {
        u->camera=NULL;
        return false;
    }
    usb_reset(u,fast);
    return true;
}
bool usb_end(Usb *u) {
    if(!u || !u->camera) return false;
    bool ok=u->remote || u->webcam || disk_detach(&u->disk);
    remote_reset(u->remote);
    clear(u,sizeof *u);
    return ok;
}
static unsigned interval(bool fast) { return fast?333333:1000000; }
static unsigned maximum(bool fast) { return fast?260000:96000; }
static unsigned service(bool fast) { return fast?1024:1023; }

static unsigned config(const Usb *u,u8 *p,u8 type) {
    bool video=u->webcam,fast=type==DESC_OTHER?!u->fast:u->fast;
    u8 *end=p;
#define ADD(...) do { const u8 part[]={__VA_ARGS__};bytes(end,part,sizeof part);end+=sizeof part; } while(0)
    ADD(9,type,0,0,video?2:1,1,0,u->id.self_power?0xc0:0x80,u->id.power_2ma);
    if(u->remote) {
        ADD(9,4,0,0,0,0xff,0x48,1,0);
    } else if(!video) {
        ADD(9,4,0,0,2,8,6,0x50,0);
        ADD(7,5,IN,2,fast?0:64,fast?2:0,0);
        ADD(7,5,OUT,2,fast?0:64,fast?2:0,0);
    } else {
        ADD(8,11,0,2,14,3,0,0);
        ADD(9,4,0,0,0,14,1,0,0);
        u8 *vc=end;
        ADD(13,36,1,0x10,1,0,0,0,0,0,0,1,1);
        store32(vc+7,48000000);
        ADD(18,36,2,1,1,2,0,0,0,0,0,0,0,0,3,0,0,0);
        ADD(9,36,3,2,1,1,0,1,0);
        store16(vc+5,end-vc);
        ADD(9,4,1,0,0,14,2,0,0);
        u8 *vs=end;
        ADD(14,36,1,1,0,0,VIDEO_EP,0,2,0,0,0,1,0);
        ADD(11,36,6,1,1,0,1,0,0,0,0);
        u8 *frame=end;
        ADD(30,36,7,1,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1,0,0,0,0);
        store16(frame+5,fast?1280:320);
        store16(frame+7,fast?720:240);
        store32(frame+9,fast?1000000:250000);
        store32(frame+13,maximum(fast)*(fast?30:10)*8);
        store32(frame+17,maximum(fast));
        store32(frame+21,interval(fast));
        store32(frame+26,interval(fast));
        ADD(6,36,13,1,1,4);
        store16(vs+4,end-vs);
        ADD(9,4,1,1,1,14,2,0,0);
        u8 *ep=end;
        ADD(7,5,VIDEO_EP,5,0,0,1);
        store16(ep+4,service(fast));
    }
#undef ADD
    store16(p+2,end-p);
    return end-p;
}
static int descriptor(const Usb *u,unsigned value,unsigned lang,u8 *p) {
    unsigned type=value>>8,index=value&255;
    if(type==DESC_STRING) {
        if(!index) {
            store16(p,0x304);store16(p+2,0x409);return 4;
        }
        if(index>2 || (lang!=0x409 && lang)) return -1;
        const char *s=index==1?"Hackmera":u->remote?"Hackmera Remote":u->webcam?"Hackmera Webcam":"Hackmera Card";
        unsigned n=2;
        while(*s) { p[n++]=*s++;p[n++]=0; }
        p[0]=n;p[1]=3;return n;
    }
    if(index || lang) return -1;
    if(type==DESC_DEVICE || type==DESC_QUALIFIER) {
        p[0]=type==DESC_DEVICE?18:10;
        p[1]=type;
        store16(p+2,0x0200);
        if(u->webcam) { p[4]=0xef;p[5]=2;p[6]=1; }
        p[7]=64;
        if(type==DESC_DEVICE) {
            store16(p+8,u->id.vendor);
            store16(p+10,u->id.product);
            store16(p+12,u->id.revision);
            p[14]=1;p[15]=2;p[17]=1;
        } else p[8]=1;
        return p[0];
    }
    if(type==DESC_CONFIG || type==DESC_OTHER) return config(u,p,type);
    return -1;
}
static int video_class(Usb *u,const u8 *s,const u8 *payload,u8 *p) {
    unsigned index=read16(s+4),sel=s[3],len=read16(s+6);
    if(s[2] || (s[0]!=0x21 && s[0]!=0xa1)) return -1;
    if(!index && sel==2 && s[0]==0xa1 && s[1]==0x81) {
        p[0]=u->error;u->error=0;return 1;
    }
    if(index!=1 || (sel!=1 && sel!=2)) {u->error=6;return -1;}
    if(s[0]==0x21) {
        if(s[1]!=1 || (len!=26 && len!=34) || !payload || u->alt) {
            u->error=2;return -1;
        }
        if(sel==2) {
            if(payload[2]!=1 || payload[3]!=1 || read32(payload+4)!=interval(u->fast)) {
                u->error=4;return -1;
            }
            u->committed=true;
        }
        return 0;
    }
    switch(s[1]) {
    case 0x85:store16(p,34);return 2;
    case 0x86:p[0]=3;return 1;
    case 0x84:return 34;
    case 0x81:case 0x82:case 0x83:case 0x87:
        p[0]=p[2]=p[3]=1;
        store32(p+4,interval(u->fast));
        store32(p+18,maximum(u->fast));
        store32(p+22,service(u->fast));
        store32(p+26,48000000);
        p[30]=3;p[31]=p[32]=p[33]=0x11;
        return 34;
    default:u->error=7;return -1;
    }
}
u32 usb_checksum(const u8 *p,unsigned n) {
    u32 crc=~0u;
    while(n--) {
        crc^=*p++;
        for(int b=0;b<8;b++) crc=crc&1?(crc>>1)^0xedb88320u:crc>>1;
    }
    return ~crc;
}
static bool clock_available(const Usb *u) {
    return !u->webcam && u->disk.phase==BOT_COMMAND && !u->disk.ejected && !u->disk.halt &&
        u->disk.card && u->disk.card->owner==COMPUTER_ACCESS && !u->disk.card->writing &&
        u->disk.card->session==u->disk.session && u->rtc.adjust && u->rtc.sample &&
        u->rtc.first_year>=2000 && u->rtc.first_year<=2099 && u->info.sequence!=0;
}
static int set_clock(Usb *u,const u8 *p) {
    if(!clock_available(u) || !p || !same(p,"HMT1",4) ||
       read32(p+4)!=u->info.sequence || u->info.uptime-read32(p+8)>3 ||
       read32(p+12)!=u->clock_receipt || !read32(p+16) || read32(p+16)==u->clock_receipt ||
       p[27] || read32(p+28)!=usb_checksum(p,28)) return -1;
    Clock desired={read16(p+20),p[22],p[23],p[24],p[25],p[26]};
    Clock actual;
    if(!rtc_update(u->rtc,desired,&actual)) return -1;
    u->camera->now=actual;
    u->clock_receipt=read32(p+16);
    return 0;
}
static int information(Usb *u,u8 *p) {
    const UsbInfo *i=&u->info;
    const Camera *c=u->camera;
    const Volume *v=u->disk.card;
    bytes(p,"HMU1",4);
    store16(p+4,i->board);store16(p+6,i->sensor);
    p[8]=i->major;p[9]=i->minor;p[10]=i->patch;
    p[11]=i->charging|i->external_power<<1|i->confirmed_boot<<2|c->sensor_ready<<3|
        u->webcam<<4|u->disk.ejected<<5|(v && (v->unsafe||v->readonly))<<6;
    store32(p+12,i->build);store32(p+16,i->uptime);
    store32(p+20,i->sequence);store32(p+24,v?v->io.count:0);
    p[28]=c->battery<0 || c->battery>3?255:c->battery;
    if(clock_available(u)) p[29]=u->rtc.first_year-1999;
    bool valid=u->rtc.sample?rtc_read(u->rtc,&u->camera->now):clock_valid(c->now);
    if(valid) {
        store16(p+30,c->now.year);
        p[32]=c->now.month;p[33]=c->now.day;p[34]=c->now.hour;p[35]=c->now.minute;p[36]=c->now.second;
    }
    store32(p+40,c->settings.generation);
    store32(p+44,c->settings.config_id);
    store32(p+48,c->settings.active);
    store32(p+52,u->clock_receipt);
    store32(p+60,usb_checksum(p,60));
    return 64;
}
bool usb_valid_receipt(const u8 data[64]) {
    return same(data,"HMU1",4) && read32(data+60)==usb_checksum(data,60) && read32(data+20) &&
        !(data[11]&0x90) && (data[28]<4 || data[28]==255) && !data[29] && !read32(data+52);
}
bool usb_receipt(Camera *c,Volume *v,UsbInfo info,u8 out[64]) {
    if(!c || !v || !info.sequence || !storage_local(v)) return false;
    Usb snapshot={.camera=c,.disk={.card=v},.info=info};
    clear(out,64);
    return information(&snapshot,out)==64 && usb_valid_receipt(out);
}
static int request(Usb *u,const u8 *s,const u8 *payload,u8 *p) {
    unsigned value=read16(s+2),index=read16(s+4),len=read16(s+6);
    if(s[0]==0x80 && s[1]==GET_DESCRIPTOR) return descriptor(u,value,index,p);
    if(s[0]==0 && s[1]==SET_ADDRESS && !index && !len && value<128 && !u->configuration) {
        u->address=value;return 0;
    }
    if(s[0]==0 && s[1]==SET_CONFIG && !index && !len && value<=1) {
        usb_discard(u);
        remote_reset(u->remote);
        reset_video(u);
        disk_reset(&u->disk,true);
        u->configuration=value;
        return 0;
    }
    if(s[0]==0x80 && s[1]==GET_CONFIG && !index && !value && len==1) {
        p[0]=u->configuration;return 1;
    }
    if(s[0]==0x80 && !s[1] && !index && !value && len==2) {
        p[0]=u->id.self_power?1:0;return 2;
    }
    if(!u->configuration) return -1;
    if(u->remote && (s[0]&0x60)) return -1;
    if(s[0]==0x40 && s[1]==0x54 && value==1 && !index && len==32) return set_clock(u,payload);
    if(s[0]==0xc0 && s[1]==0x48 && value==1 && !index && len==64) return information(u,p);
    if((s[0]==0x40 || s[0]==0xc0) && value==1) return usb_download(u,s,payload,p);
    if(s[0]==0x21 || s[0]==0xa1) {
        if(u->webcam) return video_class(u,s,payload,p);
        if(value || index) return -1;
        if(s[0]==0xa1 && s[1]==0xfe && len==1) return 1;
        if(s[0]==0x21 && s[1]==0xff && !len) { disk_reset(&u->disk,false);return 0; }
        return -1;
    }
    if((s[0]&127)==1 && index<=(unsigned)u->webcam) {
        if(s[0]==0x81 && !s[1] && !value && len==2) return 2;
        if(s[0]==0x81 && s[1]==GET_INTERFACE && !value && len==1) {
            p[0]=index?u->alt:0;return 1;
        }
        if(s[0]==1 && s[1]==SET_INTERFACE && !len && value<=index) {
            if(index) {
                if(value && !u->committed) return -1;
                u->alt=value;
                u->frame=NULL;
                u->loss=false;
            }
            return 0;
        }
    }
    if((s[0]&127)==2 && !value) {
        unsigned pipe=index==IN?HALT_IN:index==OUT?HALT_OUT:0;
        if(!index || index==0x80 || (u->webcam && index==VIDEO_EP && u->alt)) {
            if(s[0]==0x82 && !s[1] && len==2) return 2;
        } else if(!u->remote && !u->webcam && pipe) {
            if(s[0]==0x82 && !s[1] && len==2) { p[0]=!!(u->disk.halt&pipe);return 2; }
            if(s[0]==2 && !len && s[1]==CLEAR_FEATURE) {disk_clear_halt(&u->disk,pipe);return 0;}
            if(s[0]==2 && !len && s[1]==SET_FEATURE) {u->disk.halt|=pipe;return 0;}
        }
    }
    return -1;
}
int usb_control(Usb *u,const u8 setup[8],const u8 *payload,unsigned n,u8 *reply,unsigned cap) {
    if(!u || !u->camera || !setup) return -1;
    unsigned len=read16(setup+6);
    bool in=setup[0]&128;
    if((n && !payload) || n!=(in?0:len) || (in && (!reply || !cap))) return -1;
    if(u->remote && u->configuration && (setup[0]==0xc0 || setup[0]==0x40))
        return remote_control(u->remote,u->camera,setup,payload,reply,cap);
    u8 result[REPLY_MAX];
    clear(result,sizeof result);
    int size=request(u,setup,payload,result);
    if(size<0) return -1;
    if((unsigned)size>len) size=len;
    if((unsigned)size>cap) return -1;
    if(size) bytes(reply,result,size);
    return size;
}
bool usb_receive(Usb *u,const u8 *packet,unsigned count) {
    return u->configuration && !u->remote && !u->webcam && disk_out(&u->disk,packet,count);
}
bool usb_frame(Usb *u,const u8 *jpeg,u32 length) {
    if(!u->configuration || !u->webcam || !u->alt || !u->committed || u->frame ||
       !jpeg || length<4 || length>maximum(u->fast) || read16(jpeg)!=0xd8ff ||
       read16(jpeg+length-2)!=0xd9ff) return false;
    u->frame=jpeg;
    u->length=length;
    u->sent=0;
    u->loss=false;
    u->frame_id^=1;
    return true;
}
void usb_missed(Usb *u) {
    if(u->frame) u->loss=true;
}
unsigned usb_transmit(Usb *u,u8 *p,unsigned cap) {
    if(!u->configuration || !p || u->remote) return 0;
    if(!u->webcam) return disk_in(&u->disk,p,cap);
    if(!u->frame || cap<service(u->fast)) return 0;
    u32 n=u->loss?0:u->length-u->sent;
    if(n>service(u->fast)-2) n=service(u->fast)-2;
    p[0]=2;
    p[1]=0x80|u->frame_id;
    bytes(p+2,u->frame+u->sent,n);
    u->sent+=n;
    if(u->loss || u->sent==u->length) {
        p[1]|=u->loss?0x42:2;
        u->frame=NULL;
    }
    return n+2;
}
