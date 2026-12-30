#include "block_image.h"
#include "ff.h"
#include "diskio.h"

static void exfat_safety(void) {
    TestCard d;
    Volume v;
    Blocks b=make_image(&d,"build/exfat.img",250000000);
    Clock t={2026,12,28,12,1,1};
    assert(storage_begin(&v,b,t) && storage_format(&v,true) && v.exfat);
    assert(!v.mark_owned && !v.needs_check);
    u8 p[512],q[512];
    assert(image_read(&d,0,p,1));
    u32 start=read32(p+454);
    assert(start && image_read(&d,start,p,1) && !(p[106]&6));
    assert(f_mkdir("DCIM")==FR_OK);
    assert(!v.mark_owned && image_read(&d,start,p,1) && !(p[106]&6));
    /* Mimic an in-flight metadata write and the same sector in a stale cache. */
    assert(disk_write(0,p,(uint64_t)start+0x100000000ull,1)==RES_PARERR);
    assert(disk_write(0,p,start,1)==RES_OK);
    assert(v.mark_owned && image_read(&d,start,q,1) && (q[106]&2));
    assert(disk_ioctl(0,CTRL_SYNC,NULL)==RES_OK && !v.mark_owned);
    assert(image_read(&d,start,q,1) && !(q[106]&2));
    assert(disk_write(0,p,start,1)==RES_OK && v.mark_owned);
    d.fail_flush=true;
    assert(disk_ioctl(0,CTRL_SYNC,NULL)==RES_ERROR && v.owner==IO_STOP);
    storage_lost(&v);
    d.fail_flush=false;
    assert(storage_begin(&v,b,t) && storage_mount(&v) && v.needs_check);
    assert(f_mkdir("OTHER")==FR_OK && !v.mark_owned);
    assert(image_read(&d,start,q,1) && (q[106]&2));
    storage_lost(&v);
    q[106]=4;
    assert(image_write(&d,start,q,1));
    int writes=d.writes;
    assert(storage_begin(&v,b,t) && storage_mount(&v) && !storage_writable(&v));
    assert(f_mkdir("BLOCKED")==FR_WRITE_PROTECTED && d.writes==writes);
    storage_lost(&v);
    q[106]=0; q[100]^=1;
    assert(image_write(&d,start,q,1));
    writes=d.writes;
    assert(storage_begin(&v,b,t) && !storage_mount(&v) && d.writes==writes);
    storage_lost(&v);
    assert(image_write(&d,start,p,1));
    writes=d.writes;
    b.count/=2;
    assert(storage_begin(&v,b,t) && !storage_mount(&v) && d.writes==writes);
    storage_lost(&v);
    assert(!fclose(d.disk));
    puts("PASS  exFAT checksum, warning ownership, failed flush, truncated media and read-only hardware faults");
}
/* Two readable but inconsistent maps, as observed on an older camera card.
   Reproduce in a disposable image. No tests address an actual card. */
static void mirrors(bool wide) {
    TestCard d;
    Volume v;
    Blocks b=make_image(&d,wide?"build/mirrors32.img":"build/mirrors16.img",
                        wide?61071360:2097152);
    Clock t={2026,12,28,12,1,1};
    assert(storage_begin(&v,b,t) && storage_format(&v,true));
    assert(f_mkdir("DCIM")==FR_OK);
    u32 space=0;
    assert(storage_free(&v,&space));
    storage_lost(&v);
    u8 boot[512],map[512],original[512];
    assert(image_read(&d,0,boot,1));
    u32 start=read32(boot+454);
    assert(start && image_read(&d,start,boot,1));
    u32 first=start+read16(boot+14),length=wide?read32(boot+36):read16(boot+22);
    assert(boot[16]==2 && length>10 && (!!read16(boot+22))!=wide);
    assert(image_read(&d,first+9,map,1));
    assert(image_read(&d,first+length+9,original,1) && same(map,original,512));
    assert(read32(map+28)==0);
    if(wide) store32(map+28,0x0fffffffu);
    else store16(map+28,0xffff);
    assert(image_write(&d,first+length+9,map,1));
    int writes=d.writes;
    assert(storage_begin(&v,b,t) && storage_mount(&v));
    assert(storage_local(&v) && !storage_writable(&v) && v.needs_check);
    assert(f_stat("DCIM",NULL)==FR_OK && f_mkdir("BLOCKED")==FR_WRITE_PROTECTED);
    assert(!storage_format(&v,true) && storage_host(&v));
    assert(storage_read(&v,first+9,map,1) && !storage_write(&v,first+9,map,1));
    assert(storage_return(&v,true) && !storage_writable(&v) && d.writes==writes);
    storage_lost(&v);
    if(wide) {
        /* Explicit active-table selection changes the free count. Writes must
           reach that copy only. Invalid indices must never reach the disk. */
        boot[40]=0x82;
        assert(image_write(&d,start,boot,1));
        assert(storage_begin(&v,b,t) && !storage_mount(&v));
        storage_lost(&v);
        boot[40]=0x81;
        assert(image_write(&d,start,boot,1) && image_read(&d,first,original,1));
        assert(storage_begin(&v,b,t) && storage_mount(&v) && storage_writable(&v));
        u32 available=0;
        assert(storage_free(&v,&available) && available+boot[13]==space);
        assert(f_mkdir("ACTIVE")==FR_OK);
        assert(image_read(&d,first,map,1) && same(map,original,512));
        assert(image_read(&d,first+length,map,1) && !same(map,original,512));
        storage_lost(&v);
    } else {
        /* A boot warning alone does not establish a broken allocation map. */
        assert(image_write(&d,first+length+9,original,1));
        boot[37]|=1;
        assert(image_write(&d,start,boot,1));
        assert(storage_begin(&v,b,t) && storage_mount(&v) && v.needs_check && storage_writable(&v));
        storage_lost(&v);
    }
    assert(!fclose(d.disk));
}
int main(void) {
    mirrors(false);
    mirrors(true);
    puts("PASS  FAT16/32 inconsistent mirrors stay readable, single active FAT selection, write isolation");
    exfat_safety();
    TestCard d;
    Volume v;
    Blocks b=make_image(&d,"build/media.img",131072);
    Clock t={2026,12,28,12,1,1};
    assert(storage_begin(&v,b,t) && !storage_mount(&v));
    assert(!storage_format(&v,false) && storage_format(&v,true));
    u32 free=0;
    assert(storage_writable(&v) && storage_free(&v,&free) && free>110000);
    u8 sector[512];
    assert(!storage_read(&v,0,sector,1));
    assert(f_mkdir("DCIM")==FR_OK);
    v.open_files++;
    assert(!storage_host(&v) && !storage_format(&v,true));
    v.open_files--;
    assert(storage_host(&v) && !storage_local(&v) && !storage_writable(&v));
    assert(f_mkdir("CAMERA")==FR_NOT_ENABLED);
    assert(!storage_format(&v,true));
    assert(!storage_read(&v,0xffffffff,sector,1));
    assert(!storage_write(&v,b.count-1,sector,2));
    assert(storage_read(&v,0,sector,1) && read16(sector+510)==0xaa55);
    assert(storage_write(&v,0,sector,1));
    assert(storage_return(&v,true) && storage_writable(&v));
    assert(storage_host(&v) && storage_write(&v,0,sector,1));
    assert(storage_return(&v,false) && !storage_writable(&v));
    assert(f_mkdir("CAMERA")==FR_WRITE_PROTECTED);
    storage_lost(&v);
    assert(storage_begin(&v,b,t) && storage_mount(&v) && storage_host(&v));
    assert(storage_write(&v,0,sector,1));
    d.fail_flush=true;
    assert(!storage_return(&v,true) && v.owner==IO_STOP);
    assert(!storage_read(&v,0,sector,1) && !storage_write(&v,0,sector,1));
    storage_lost(&v);
    d.fail_flush=false;
    assert(storage_begin(&v,b,t) && storage_mount(&v) && storage_host(&v));
    d.fail_at=d.writes+1;
    assert(!storage_write(&v,0,sector,1));
    assert(!storage_return(&v,true) && v.unsafe);
    storage_lost(&v);
    b.write=NULL;
    assert(storage_begin(&v,b,t) && storage_mount(&v) && !storage_writable(&v));
    assert(!storage_format(&v,true) && storage_host(&v) && !storage_write(&v,0,sector,1));
    d.present=false;
    assert(!storage_return(&v,true) && !storage_read(&v,0,sector,1));
    storage_lost(&v);
    fclose(d.disk);
    puts("PASS  Single-owner card handover, bounds, write protection and interrupted USB transfers");
}
