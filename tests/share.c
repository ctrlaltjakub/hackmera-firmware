#include "block_image.h"
#include "usb.h"
#include "library.h"

static Camera camera;
static Usb device;
static u8 work[CFG_V2],original[CFG_V2];
static Volume v;
static TestCard d;
static const UsbIdentity id={0xffff,0xfffe,0x100,44,true};
static const UsbInfo info={.major=1,.minor=4,.patch=2,.sensor=0x140a,.board=17,.build=217,.confirmed_boot=true};
static void save(const char *name,const void *data,u32 len) {
    FIL f;
    UINT wrote;
    assert(f_open(&f,name,FA_WRITE|FA_CREATE_ALWAYS)==FR_OK);
    assert(f_write(&f,data,len,&wrote)==FR_OK && wrote==len && f_close(&f)==FR_OK);
}
static void check(const char *name,u8 *bytes,u32 n) {
    FILE *f=fopen(name,"wb");
    assert(f && fwrite(bytes,1,n,f)==n && !fclose(f));
}
static void share(unsigned expected_seq) {
    bool acknowledged=false;
    assert(usb_share(&device,&camera,&v,id,true,info,(Rtc){0},work,&acknowledged));
    assert(acknowledged==(expected_seq!=0) && device.info.sequence==expected_seq && !storage_local(&v));
    u32 crc=device.card_receipt;
    assert(usb_end(&device) && storage_local(&v));
    if(expected_seq) {
        u8 data[64];
        assert(library_read_fixed(&v,expected_seq&1?"HMUSB1.ID":"HMUSB0.ID",data,64));
        assert(crc==usb_checksum(data,60));
    } else assert(!crc);
}
int main(void) {
    Blocks b=make_image(&d,"build/handoff.img",131072);
    camera_init(&camera);
    camera.battery=2;
    camera.card=camera.attached=camera.sensor_ready=true;
    camera.mode=USB_CARD;
    camera.now=(Clock){2026,12,28,12,42,18};
    assert(storage_begin(&v,b,camera.now) && storage_format(&v,true));
    assert(f_mkdir("DCIM")==FR_OK);
    FILE *f=fopen("tests/data/v2.hmf","rb");
    assert(f && fread(original,1,sizeof original,f)==sizeof original && !fclose(f));
    save("HACKMERA.DAT",original,sizeof original);
    Settings *s=&camera.settings;
    assert(library_settings(&v,s,work) && !s->config_slot && s->count==2);
    s->prefs.photo_stamp=STAMP_TIME;
    s->prefs.start=1;
    s->prefs.sounds=30;
    assert(library_store(&v,s));
    v.open_files=1;
    assert(!usb_share(&device,&camera,&v,id,true,info,(Rtc){0},work,NULL));
    v.open_files=0;
    share(1);
    assert(library_read_fixed(&v,"HMSET0.CFG",work,CFG_V2));
    check("build/HMSET0.CFG",work,CFG_V2);
    assert(library_read_fixed(&v,"HMUSB1.ID",work,64) && usb_valid_receipt(work));
    check("build/HMUSB1.ID",work,64);
    assert(library_settings(&v,s,work) && s->config_slot==1 && s->count==2 && s->prefs.sounds==30);
    assert(s->prefs.start==1 && s->prefs.photo_stamp==STAMP_TIME && !s->generation);
    for(unsigned i=1;i<=260;i++) {
        const char *name=i%2?"HMSET1.CFG":"HMSET0.CFG";
        s->prefs.start=(i+1)%3;
        assert(settings_export(s,work,i));
        save(name,work,i==1?470:CFG_V2);
        if(i==1) {
            assert(library_settings(&v,s,work) && s->revision==0 && s->prefs.start==1);
            s->prefs.start=2;
            assert(settings_export(s,work,1));
            work[48]^=1;
            save(name,work,sizeof work);
            assert(library_settings(&v,s,work) && s->revision==0 && s->prefs.start==1);
            s->prefs.start=2;
            assert(settings_export(s,work,1));
            save(name,work,sizeof work);
        }
        assert(library_settings(&v,s,work) && s->revision==(i&255) && s->prefs.start==(i+1)%3);
        assert(s->prefs.sounds==30 && s->prefs.photo_stamp==STAMP_TIME);
    }
    share(2);share(3);
    assert(library_read_fixed(&v,"HACKMERA.DAT",work,CFG_V2) && same(work,original,CFG_V2));
    save("HMUSB0.ID","private",7);
    share(0);
    assert(library_read_fixed(&v,"HMUSB0.ID",work,7) && same(work,"private",7));
    assert(settings_export(s,work,99));
    save("HMSET1.CFG",work,CFG_V2);
    assert(!library_settings(&v,s,work));
    storage_lost(&v);
    assert(!fclose(d.disk));
    puts("PASS  Legacy import, untouched source, 260 independent revisions, torn and conflicting versions, USB handoff receipt");
}
