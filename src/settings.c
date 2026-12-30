#include "settings.h"

static const char names[ORIGINALS][16]={
    "NORMAL","WARM","COOL","MONOCHROME","FILM STRIP","RETRO DESKTOP",
    "STICKERS","1987","PIXEL RED","PIXEL BLUE","PIXEL YELLOW","PIXEL GREY"
};
void settings_init(Settings *s) {
    clear(s,sizeof *s);
    s->prefs=(Preferences){ .filters=4095,.detail=1,.remember=1,.sounds=31 };
}
static bool prefs_valid(Preferences p) {
    return p.filters<4096 && (p.filters&1) && p.start<3 && p.flash<3 && p.remember<2 &&
        p.raw<2 && p.detail<2 && p.sounds<32 && p.photo_stamp<3 && p.video_stamp<2 && p.order<3;
}
static int resolve(const Settings *s,u32 id) {
    if(id<ORIGINALS && (s->prefs.filters & (1u<<id))) return id;
    for(int i=0;i<s->count;i++) if(s->films[i].id==id) return ORIGINALS+i;
    return 0;
}
int active_index(const Settings *s) { return resolve(s,s->active); }
static u32 key(const Settings *s,int index) {
    return index<ORIGINALS ? (u32)index : s->films[index-ORIGINALS].id;
}
void step_film(Settings *s,int dir) {
    int i=active_index(s);
    do i=wrap(i,dir,ORIGINALS+s->count);
    while(i<ORIGINALS && !(s->prefs.filters & (1<<i)));
    s->active=key(s,i);
}
const char *film_name(const Settings *s) {
    int i=active_index(s);
    return i<ORIGINALS?names[i]:s->films[i-ORIGINALS].name;
}
static bool validate_look(const u8 *p,const u8 *q) {
    static const int8_t min[32]={
        -64,-80,-64,-64,0,-100,-40,-40,-48,-48,0,1,0,-40,-40,-40,
        -9,-64,-64,-64,-64,-64,-100,-48,-64,0,0,0,0,0,-100,-64
    };
    static const int8_t max[32]={
        64,80,64,64,76,100,40,40,48,48,48,4,90,40,40,40,
        9,64,64,64,64,64,100,64,64,64,23,64,23,64,100,64
    };
    const int limits[3]={30,100,64};
    for(int j=0;j<32;j++) {
        int n=(int8_t)(j<16?p[j]:q?q[j-16]:0);
        if(n<min[j] || n>max[j]) return false;
    }
    for(int j=0;q && j<24;j++) {
        int n=(int8_t)q[j+16],bound=limits[j%3];
        if(n < -bound || n>bound) return false;
    }
    return true;
}
/* Validate the entire input before changing any live settings. A build hint in
 * byte 19 of a legacy file never selects a physical driver. */
bool settings_import(Settings *s,const u8 *data,u32 len) {
    _Static_assert(sizeof(Look)==16,"legacy dial count");
    bool ext=len==CFG_V2;
    if((!ext && len!=CFG_V1) || !same(data,ext?"HMF2":"HMF1",4) ||
       read32(data+4)!=fingerprint(data+8,len-8) || data[8]>MAX_FILMS) return false;
    Preferences p={
        .start=data[9],.flash=data[10],.remember=data[11],.raw=data[12],.sounds=data[13],
        .filters=read16(data+14),.detail=data[17],.photo_stamp=s->prefs.photo_stamp,
        .video_stamp=s->prefs.video_stamp,.order=s->prefs.order
    };
    if(data[22]==1) {
        p.photo_stamp=data[28];
        p.video_stamp=data[29];
        p.order=data[30];
    }
    if(!prefs_valid(p)) return false;
    for(int i=0;i<data[8];i++) {
        const u8 *a=data+32+552*i;
        u32 id=read32(a);
        if(!(id>>31) || !a[4] || a[23] || !validate_look(a+24,ext?data+CFG_V1+40*i:0)) return false;
        for(int j=0;j<i;j++) if(read32(data+32+552*j)==id) return false;
        for(int j=4;j<23 && a[j];j++) if(a[j]<32 || a[j]>126) return false;
    }
    s->config_id=read32(data+4);
    s->revision=data[21];
    s->config_slot=0;
    s->generation=0;
    s->prefs=p;
    s->count=data[8];
    for(int i=0;i<s->count;i++) {
        const u8 *a=data+32+552*i;
        Film *f=s->films+i;
        f->id=read32(a);
        bytes(f->name,a+4,20);
        bytes(&f->look,a+24,16);
        if(ext) bytes(&f->extra,data+CFG_V1+40*i,40);
        else clear(&f->extra,40);
        for(int j=0;j<256;j++) f->icon[j]=read16(a+40+2*j);
    }
    s->active=p.remember?key(s,resolve(s,read32(data+24))):0;
    return true;
}
/* The first native slot is seeded from already validated settings. Current
 * state, artwork and all 56 dials survive without changing any legacy file. */
bool settings_export(const Settings *s,u8 work[CFG_V2],u8 revision) {
    if(!prefs_valid(s->prefs) || s->count<0 || s->count>MAX_FILMS) return false;
    const Preferences *p=&s->prefs;
    clear(work,CFG_V2);
    bytes(work,"HMF2",4);
    work[8]=s->count;
    work[9]=p->start; work[10]=p->flash; work[11]=p->remember;
    work[12]=p->raw; work[13]=p->sounds;
    store16(work+14,p->filters);
    work[17]=p->detail;
    work[20]=1; work[21]=revision; work[22]=1;
    store32(work+24,p->remember?s->active:0);
    work[28]=p->photo_stamp; work[29]=p->video_stamp; work[30]=p->order;
    for(int i=0;i<s->count;i++) {
        const Film *f=s->films+i;
        u8 *a=work+32+i*552;
        store32(a,f->id);
        bytes(a+4,f->name,20);
        bytes(a+24,&f->look,16);
        bytes(work+CFG_V1+40*i,&f->extra,40);
        for(int j=0;j<256;j++) store16(a+40+2*j,f->icon[j]);
    }
    store32(work+4,fingerprint(work+8,CFG_V2-8));
    return true;
}
bool settings_restore(Settings *s,const u8 *data,u32 len) {
    bool legacy=len==28;
    if((!legacy && len!=SAVED_BYTES) || !same(data,legacy?"HMS1":"HMS2",4) ||
       read32(data+4)!=fingerprint(data+8,len-8) || read32(data+8)!=s->config_id) return false;
    u32 generation=read32(data+12);
    if(!generation || (s->generation && (int32_t)(generation-s->generation)<=0)) return false;
    Preferences p=s->prefs;
    p.start=data[20]; p.flash=data[21]; p.remember=data[22];
    p.raw=data[23]; p.sounds=data[24]; p.detail=data[26];
    if(!legacy) {
        p.photo_stamp=data[28]; p.video_stamp=data[29]; p.order=data[30];
        p.filters=read16(data+32);
    }
    if(!prefs_valid(p)) return false;
    s->generation=generation;
    s->prefs=p;
    s->active=p.remember?key(s,resolve(s,read32(data+16))):0;
    return true;
}
void settings_save(const Settings *s,u8 d[SAVED_BYTES]) {
    clear(d,SAVED_BYTES);
    bytes(d,"HMS2",4);
    store32(d+8,s->config_id);
    store32(d+12,s->generation+1u?s->generation+1u:1u);
    store32(d+16,s->prefs.remember?s->active:0);
    const Preferences *p=&s->prefs;
    d[20]=p->start; d[21]=p->flash; d[22]=p->remember;
    d[23]=p->raw; d[24]=p->sounds; d[26]=p->detail;
    d[28]=p->photo_stamp; d[29]=p->video_stamp; d[30]=p->order;
    store16(d+32,p->filters);
    store32(d+4,fingerprint(d+8,SAVED_BYTES-8));
}
static int days(unsigned year,unsigned m) {
    static const u8 count[]={0,31,28,31,30,31,30,31,31,30,31,30,31};
    return m==2 && !(year%4) && (year%100 || !(year%400)) ? 29 : count[m];
}
bool clock_valid(Clock t) {
    return t.year>=2000 && t.year<=2099 && t.month && t.month<=12 && t.day &&
        t.day<=days(t.year,t.month) && t.hour<24 && t.minute<60 && t.second<60;
}
void clock_edit(Clock *t,unsigned field,int dir,unsigned first_year) {
    switch(field) {
    case 0:
        if(first_year<2000 || first_year>2099) return;
        t->year=first_year+wrap((int)t->year-(int)first_year,dir,2100-first_year);
        break;
    case 1: t->month=1+wrap(t->month-1,dir,12); break;
    case 2: t->day=1+wrap(t->day-1,dir,days(t->year,t->month)); break;
    case 3: t->hour=wrap(t->hour,dir,24); break;
    case 4: t->minute=wrap(t->minute,dir,60); break;
    }
    t->day=limit(t->day,1,days(t->year,t->month));
}
unsigned stamp(char out[20],Clock t,int order,bool time) {
    if(!clock_valid(t)) { out[0]=0; return 0; }
    if(order==ORDER_YMD) {
        number(out,4,t.year); out[4]='-'; number(out+5,2,t.month); out[7]='-'; number(out+8,2,t.day);
    } else {
        number(out,2,order==ORDER_DMY?t.day:t.month); out[2]='-';
        number(out+3,2,order==ORDER_DMY?t.month:t.day); out[5]='-'; number(out+6,4,t.year);
    }
    if(time) {
        out[10]=' '; number(out+11,2,t.hour); out[13]=':'; number(out+14,2,t.minute);
        out[16]=':'; number(out+17,2,t.second);
    }
    unsigned n=time?19:10;
    out[n]=0;
    return n;
}
