#include "block_image.h"
#include "library.h"
#include <string.h>

static Library list;
static Camera c;
static u8 raw[SENSOR_BYTES],gp[960*720*3/2],data[CFG_V2],frame[1024*1024];
static Scratch scratch;
static void dummy(const char *name,const void *src,u32 len) {
    FIL f;
    UINT n;
    assert(f_open(&f,name,FA_CREATE_NEW|FA_WRITE)==FR_OK);
    assert(f_write(&f,src,len,&n)==FR_OK && n==len && f_close(&f)==FR_OK);
}
static bool exists(const char *name) { return f_stat(name,NULL)==FR_OK; }
static void capture(Shot *s) {
    assert(develop(s,raw,gp,&scratch));
    assert(library_photo(&list,s,raw,gp,310)==OK);
}
static void rename_file(const char *a,const char *b) {
    assert(f_rename(a,b)==FR_OK);
}
static void interrupted(Volume *v,u32 id) {
    assert(id==0);
    const char *names[]={"DCIM/PICT0000.JPG","RAW/PICT0000.DNG","HMETA/PICT0000.HMR"};
    u8 j[36]={0};
    bytes(j,"HMC1",4);
    for(int k=0;k<3;k++) {
        FIL f;
        assert(f_open(&f,names[k],FA_READ)==FR_OK);
        u32 n=f_size(&f);
        u8 *p=malloc(n);
        UINT got;
        assert(p && f_read(&f,p,n,&got)==FR_OK && got==n);
        store32(j+8+8*k,n); store32(j+12+8*k,fingerprint(p,n));
        assert(f_close(&f)==FR_OK);
        free(p);
    }
    store32(j+32,fingerprint(j,32));
    rename_file(names[0],"DCIM/PICT0000.HJT");
    rename_file(names[1],"RAW/PICT0000.HDT");
    dummy("HMETA/PICT0000.HMC",j,sizeof j);
    assert(library_scan(&list,v) && list.count==0);
    assert(library_recover(&list) && list.count==1 && exists(names[0]) && exists(names[1]));
}
int main(int argc,char **argv) {
    TestCard d;
    Volume v;
    u32 sectors=62521344;
    bool external=argc==3 && !strcmp(argv[1],"external");
    const char *path=argc==1?"build/library.img":"build/test-cards/media.img";
    if(argc>1) {
        assert(argc==3 && (external || !strcmp(argv[1],"format")));
        sectors=strtoul(argv[2],NULL,10);
        assert(sectors>=1048576u && sectors<=268435456u);
    }
    Blocks b;
    if(external) {
        d=(TestCard){.present=true,.count=sectors,.disk=fopen(path,"r+b")};
        assert(d.disk);
        b=(Blocks){&d,sectors,image_present,image_read,image_write,image_sync};
    } else b=make_image(&d,path,sectors);
    camera_init(&c);
    c.card=true; c.battery=2;
    c.now=(Clock){2026,12,28,21,30,51};
    assert(storage_begin(&v,b,c.now));
    if(external) {
        assert(storage_mount(&v) && !d.writes);
        assert(!storage_format(&v,false) && !d.writes);
    } else assert(storage_format(&v,true));
    u32 available;
    assert(storage_free(&v,&available) && available>(sectors/10u)*9u && available<sectors);
    dummy("Keep me — Zażółć.txt","retained",8);
    assert(f_mkdir("DCIM")==FR_OK);
    dummy("DCIM/PICT0001.jpg.bak","keep",4);
    dummy("DCIM/PICT0002.jpg","jpeg",4);
    assert(library_scan(&list,&v) && list.count==1 && list.items[0]==2);
    assert(library_delete(&list,0) && exists("DCIM/PICT0001.jpg.bak"));
    assert(library_scan(&list,&v) && !list.count);
    FILE *src=fopen("tests/data/v2.hmf","rb");
    assert(src && fread(data,1,sizeof data,src)==sizeof data && !fclose(src));
    dummy("HACKMERA.DAT",data,sizeof data);
    assert(library_settings(&v,&c.settings,data) && c.settings.count==2);
    c.settings.prefs.photo_stamp=STAMP_TIME;
    c.settings.prefs.raw=1;
    assert(library_store(&v,&c.settings) && c.settings.generation==1);
    c.settings.prefs.order=ORDER_MDY;
    assert(library_store(&v,&c.settings) && c.settings.generation==2);
    assert(library_settings(&v,&c.settings,data) && c.settings.prefs.order==ORDER_MDY);
    assert(c.settings.prefs.photo_stamp==STAMP_TIME && c.settings.generation==2);
    Shot s;
    shutter(&s,&c,8,false);
    for(u32 i=0;i<sizeof raw;i++) raw[i]=i/3000;
    capture(&s);
    assert(list.count==1 && exists("RAW/PICT0000.DNG"));
    interrupted(&v,0);
    bool clip=true;
    Source f;
    assert(library_open(&list,0,&f,&clip) && !clip && !storage_host(&v));
    Stream read=source_stream(&f);
    u32 count=f_size(&f.object);
    assert(count<=sizeof frame && read.read(&f,frame,count));
    assert(read16(frame)==0xd8ff && source_close(&f));
    assert(library_delete(&list,0));
    assert(!exists("RAW/PICT0000.DNG") && !exists("HMETA/PICT0000.HMR") && !exists("DCIM/PICT0000.JPG"));
    capture(&s);
    assert(f_unlink("RAW/PICT0001.DNG")==FR_OK);
    assert(library_delete(&list,0) && !exists("DCIM/PICT0001.JPG"));
    capture(&s);
    assert(f_unlink("RAW/PICT0002.DNG")==FR_OK);
    dummy("RAW/PICT0002.DNG","private",7);
    assert(library_delete(&list,0) && exists("RAW/PICT0002.DNG"));
    dummy("DCIM/NOTE.TXT","hello",5);
    dummy("RAW/PICT0003.DNG","previous",8);
    capture(&s);
    assert(list.items[0]==4 && exists("DCIM/PICT0004.JPG"));
    Recorder rec;
    assert(library_record(&list,&rec,1440,1080));
    assert(!storage_host(&v));
    for(int i=0;i<3;i++) {
        assert(movie_frame(&rec.movie,frame,count));
        assert(library_checkpoint(&rec));
    }
    assert(library_stop(&list,&rec));
    assert(library_open(&list,1,&f,&clip) && clip && source_close(&f));
    assert(library_delete(&list,1));
    assert(library_record(&list,&rec,1440,1080));
    assert(movie_frame(&rec.movie,frame,count) && movie_frame(&rec.movie,NULL,0));
    assert(source_close(&rec.file));
    assert(library_recover(&list) && list.count==2);
    assert(storage_host(&v) && !library_delete(&list,0));
    assert(storage_return(&v,true) && !library_open(&list,0,&f,&clip));
    assert(library_scan(&list,&v) && list.count==2);
    assert(library_clear(&list) && list.count==0);
    assert(exists("DCIM/NOTE.TXT") && exists("RAW/PICT0002.DNG") && exists("RAW/PICT0003.DNG"));
    capture(&s);
    assert(library_record(&list,&rec,1440,1080));
    assert(movie_frame(&rec.movie,frame,count) && library_stop(&list,&rec));
    assert(exists("Keep me — Zażółć.txt") && exists("DCIM/PICT0001.jpg.bak"));
    assert(storage_free(&v,&available) && available>(sectors/10u)*9u && available<sectors);
    assert(storage_host(&v) && !v.open_files);
    storage_lost(&v);
    assert(!fclose(d.disk));
    puts("PASS  Card captures, three RAW deletion cases, collision handling, settings and photo/movie recovery");
}
