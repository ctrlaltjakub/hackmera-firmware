#include "media.h"

/* A neighbour with the same number is not sufficient evidence for deletion.
 * The record describes the exact development and binds to the JPEG length. */
static void recipe(u8 *name,u8 *values,const Shot *shot) {
    const Settings *s=shot->settings;
    int index=active_index(s);
    const char *title=film_name(s);
    clear(name,20);
    for(int i=0;i<19 && title[i];i++) name[i]=(u8)title[i];
    if(index>=ORIGINALS) {
        const Film *f=s->films+index-ORIGINALS;
        bytes(values,&f->look,16);
        bytes(values+16,&f->extra,40);
    } else {
        clear(values,56);
        values[11]=1;
    }
}
void record(u8 d[RECORD_SIZE],const Shot *shot,u32 jpeg_size,u32 elapsed) {
    clear(d,RECORD_SIZE);
    bytes(d,"HMR1",4);
    store32(d+8,jpeg_size);
    store32(d+12,shot->settings->active);
    d[16]=active_index(shot->settings);
    d[17]=shot->settings->prefs.flash;
    d[18]=shot->raw;
    d[19]=shot->width==960;
    recipe(d+20,d+40,shot);
    d[96]=shot->battery;
    d[97]=shot->profile;
    store16(d+98,elapsed>655350?65535:elapsed/10);
    store32(d+4,fingerprint(d+8,92));
}
static void description(u8 *s,const u8 *meta) {
    static const char digits[]="0123456789abcdef";
    bytes(s,meta[19]?"Hackmera2/960/00/":"Hackmera2/800/00/",17);
    number((char *)s+14,2,meta[16]);
    for(int i=0;i<19;i++) s[17+i]=meta[20+i]?meta[20+i]:' ';
    s[36]='/';
    for(int i=0;i<56;i++) {
        u8 v=meta[40+i];
        s[37+i*2]=digits[v>>4];
        s[38+i*2]=digits[v&15];
    }
    s[149]=0;
}
static u8 *tag(u8 *p,u16 id,u16 type,u32 count,u32 value) {
    store16(p,id); store16(p+2,type);
    store32(p+4,count); store32(p+8,value);
    return p+12;
}
static void make_date(u8 *out,Clock t) {
    if(stamp((char *)out,t,ORDER_YMD,true)) out[4]=out[7]=':';
    else bytes(out,"    :  :     :  :  ",20);
}
static void exposure_id(u8 *out,const Shot *shot) {
    for(unsigned i=0;i<32;i++)
        out[i]="0123456789abcdef"[(shot->identity[i/8]>>(4*(7-i%8)))&15];
    out[32]=0;
}
unsigned write_exif(u8 *out,const Shot *shot) {
    /* APP1 content. All TIFF pointers are relative to its byte-order marker. */
    bytes(out,"Exif\0\0",6);
    u8 *base=out+6;
    clear(base,JPEG_EXIF-6);
    store32(base,0x002a4949); store32(base+4,8);
    store16(base+8,5);
    u8 *p=tag(base+10,270,2,150,224);
    p=tag(p,274,3,1,1);
    p=tag(p,305,2,9,175);
    p=tag(p,306,2,20,192);
    tag(p,34665,4,1,80);
    store16(base+80,5);
    p=tag(base+82,36864,7,4,0x31333230);
    p=tag(p,36867,2,20,192);
    p=tag(p,36868,2,20,192);
    p=tag(p,37385,3,1,shot->flash?1:0);
    tag(p,42016,2,33,384);
    exposure_id(base+384,shot);
    bytes(base+175,"Hackmera",9);
    make_date(base+192,shot->time);
    u8 meta[RECORD_SIZE];
    record(meta,shot,0,0);
    description(base+224,meta);
    return JPEG_EXIF;
}
static void header(u8 *out,const Shot *shot) {
    clear(out,DNG_HEADER);
    store32(out,0x002a4949); store32(out+4,8);
    u8 *p=tag(out+10,254,4,1,0);
    p=tag(p,256,4,1,RAW_WIDTH);
    p=tag(p,257,4,1,RAW_HEIGHT);
    p=tag(p,258,3,1,16);
    p=tag(p,259,3,1,1);
    p=tag(p,262,3,1,32803);
    p=tag(p,270,2,150,512);
    p=tag(p,271,2,9,404);
    p=tag(p,272,2,16,416);
    p=tag(p,273,4,1,DNG_HEADER);
    p=tag(p,274,3,1,1);
    p=tag(p,277,3,1,1);
    p=tag(p,278,4,1,RAW_HEIGHT);
    p=tag(p,279,4,1,RAW_WIDTH*RAW_HEIGHT*2);
    p=tag(p,284,3,1,1);
    p=tag(p,305,2,9,404);
    p=tag(p,306,2,20,432);
    p=tag(p,33421,3,2,0x00020002);
    p=tag(p,33422,1,4,0x00010102);
    p=tag(p,34665,4,1,800);
    store16(out+800,1);
    tag(out+802,42016,2,33,832);
    exposure_id(out+832,shot);
    p=tag(p,50706,1,4,0x00000401);
    p=tag(p,50707,1,4,0x00000101);
    p=tag(p,50708,2,16,416);
    p=tag(p,50710,1,3,0x00020100);
    p=tag(p,50711,3,1,1);
    p=tag(p,50714,3,1,0);
    p=tag(p,50717,4,1,1023);
    p=tag(p,50719,3,2,160);
    p=tag(p,50720,3,2,960+(720u<<16));
    p=tag(p,50721,10,9,672);
    p=tag(p,50728,5,3,752);
    p=tag(p,50778,3,1,21);
    store16(out+8,(u16)((p-out-10)/12));
    bytes(out+404,"Hackmera",9);
    bytes(out+416,"Hackmera RAW 10",16);
    make_date(out+432,shot->time);
    u8 meta[100];
    record(meta,shot,0,0);
    description(out+512,meta);
    /* Uncalibrated linear sRGB approximation until each module is measured. */
    const int matrix[9]={32405,-15371,-4985,-9693,18760,416,556,-2040,10572};
    for(int i=0;i<9;i++) {
        store32(out+672+8*i,matrix[i]);
        store32(out+676+8*i,10000);
    }
    for(int i=0;i<3;i++) {
        store32(out+752+8*i,1);
        store32(out+756+8*i,1);
    }
}
bool write_dng(Stream out,const Shot *shot,const u8 *raw) {
    u8 line[RAW_WIDTH*2];
    header(line,shot);
    if(!out.write(out.context,line,DNG_HEADER)) return false;
    for(int y=0;y<RAW_HEIGHT;y++) {
        for(int x=0;x<RAW_WIDTH;x+=4,raw+=5) {
            u8 *d=line+2*x;
            store16(d,read16(raw)&1023);
            store16(d+2,(read16(raw+1)>>2)&1023);
            store16(d+4,(read16(raw+2)>>4)&1023);
            store16(d+6,read16(raw+3)>>6);
        }
        if(!out.write(out.context,line,sizeof line)) return false;
    }
    return true;
}
bool matching_raw(const u8 m[100],u32 jpeg_size,const u8 *header_bytes,u32 n) {
    if(!jpeg_size || !same(m,"HMR1",4) || fingerprint(m+8,92)!=read32(m+4) ||
       read32(m+8)!=jpeg_size || m[18]!=1 || m[16]>27 || m[19]>1 ||
       read32(header_bytes)!=0x002a4949 || read32(header_bytes+4)!=8) return false;
    u8 expect[150];
    description(expect,m);
    if(n==740+RAW_WIDTH*RAW_HEIGHT*2) {
        /* Web 0.2.7 v008 wrote a fixed TIFF directory and no exposure ID.
         * Require that exact layout plus the complete embedded recipe. */
        return m[97]==8 && fingerprint(header_bytes,410)==0x28cb79cdu &&
               same(header_bytes+400,expect,150);
    }
    if(n!=DNG_HEADER+RAW_WIDTH*RAW_HEIGHT*2 || read16(header_bytes+8)!=32) return false;
    return read16(header_bytes+82)==270 && read32(header_bytes+86)==150 &&
           read32(header_bytes+90)==512 && read32(header_bytes+126)==DNG_HEADER &&
           same(header_bytes+512,expect,150);
}
bool matches_exposure(const u8 *jpeg,const u8 *dng) {
    if(read32(jpeg)!=0xe1ffd8ff || !same(jpeg+6,"Exif\0\0",6) ||
       read16(jpeg+12+130)!=42016 || read32(jpeg+12+138)!=384 ||
       read16(dng+802)!=42016 || read32(dng+810)!=832) return false;
    const u8 *a=jpeg+12+384,*b=dng+832;
    for(unsigned i=0;i<32;i++)
        if(a[i]!=b[i] || !((a[i]>='0' && a[i]<='9') || (a[i]>='a' && a[i]<='f'))) return false;
    return !a[32] && !b[32] && same(jpeg+12+192,dng+432,20) && same(jpeg+12+224,dng+512,150);
}
