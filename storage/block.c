#include "storage.h"
#include "ff.h"
#include "diskio.h"

static FATFS filesystem;
static Volume *current;
static bool live(const Volume *v) {
    return v && v==current && v->io.present(v->io.user);
}
bool storage_local(const Volume *v) {
    return live(v) && v->owner==CAMERA_ACCESS && v->mounted;
}
bool storage_writable(const Volume *v) {
    return storage_local(v) && !v->readonly && !v->unsafe && !v->writing;
}
static bool fault(Volume *v) {
    v->unsafe=true;
    v->owner=IO_STOP;
    return false;
}
static bool flush(Volume *v) {
    if(!live(v) || v->owner==IO_STOP || v->writing) return false;
    if(v->changed && !v->io.sync(v->io.user)) return fault(v);
    v->changed=false;
    return true;
}
bool storage_begin(Volume *v,Blocks media,Clock t) {
    if(!v || current || !media.present || !media.read || !media.count ||
       (media.write && !media.sync) || !media.present(media.user)) return false;
    *v=(Volume){.io=media,.clock=t,.readonly=!media.write,.session=1};
    current=v;
    return true;
}
static bool validate_volume(Volume *v);
static bool finish_changes(Volume *v);
bool storage_mount(Volume *v) {
    if(!live(v) || v->owner!=UNMOUNTED || v->mounted) return false;
    v->readonly=!v->io.write;
    v->owner=CAMERA_ACCESS;
    FRESULT result=f_mount(&filesystem,"",1);
    v->exfat=v->needs_check=v->mark_owned=false;
    v->mounted=result==FR_OK && validate_volume(v);
    /* We deliberately ignore a possibly stale host free-space hint. FatFs
     * only maintains the on-disk summary after a first count. Without this
     * read, a desktop still reports the amount free before camera writes. */
    u32 available;
    if(v->mounted && !storage_free(v,&available)) {
        v->mounted=false;
        fault(v);
    }
    if(!v->mounted) {
        f_mount(NULL,"",0);
        if(v->owner!=IO_STOP) v->owner=UNMOUNTED;
    }
    return v->mounted;
}
static bool release_local(Volume *v) {
    if(!live(v) || v->open_files || (v->owner!=CAMERA_ACCESS && v->owner!=UNMOUNTED) || !finish_changes(v)) return false;
    if(v->mounted && f_mount(NULL,"",0)!=FR_OK) return false;
    v->mounted=false;
    v->owner=UNMOUNTED;
    ++v->session;
    return true;
}
bool storage_end(Volume *v) {
    if(!storage_local(v) || v->unsafe || v->writing || v->open_files ||
       !v->io.sync || !release_local(v)) return false;
    /* The final readiness check is mandatory even if FatFs had already
     * flushed every dirty sector during close. */
    if(!v->io.sync(v->io.user)) return fault(v);
    current=NULL;
    return true;
}
bool storage_format(Volume *v,bool confirmed) {
    if(!confirmed || !live(v) || v->readonly || v->unsafe || !release_local(v)) return false;
    u8 sector[4096];
    /* Requested format only. Mounting an existing card never changes its type.
     * Use the SD size classes for new media. Keep one FAT on exFAT. */
    BYTE type=v->io.count<=4194304u?FM_FAT:v->io.count<=67108864u?FM_FAT32:FM_EXFAT;
    MKFS_PARM options={.fmt=type,.n_fat=type==FM_EXFAT?1:2};
    v->owner=CAMERA_ACCESS;
    if(f_mkfs("",&options,sector,sizeof sector)!=FR_OK || !flush(v)) return fault(v);
    v->owner=UNMOUNTED;
    return storage_mount(v);
}
bool storage_host(Volume *v) {
    if(!release_local(v)) return false;
    v->owner=COMPUTER_ACCESS;
    return true;
}
bool storage_flush(Volume *v) { return flush(v); }
bool storage_return(Volume *v,bool orderly) {
    if(!live(v) || v->owner!=COMPUTER_ACCESS || v->writing) return false;
    if(!orderly && v->changed) v->unsafe=true;
    if(!flush(v)) return false;
    v->owner=UNMOUNTED;
    ++v->session;
    return storage_mount(v);
}
bool storage_free(Volume *v,u32 *sectors) {
    if(!sectors || !storage_local(v)) return false;
    FATFS *fs=NULL;
    DWORD count=0;
    if(f_getfree("",&count,&fs)!=FR_OK || fs!=&filesystem || !fs->csize ||
       count>v->io.count/fs->csize) return false;
    *sectors=count*fs->csize;
    return true;
}
void storage_lost(Volume *v) {
    if(!v || v!=current) return;
    if(v->mounted) f_mount(NULL,"",0);
    v->unsafe|=v->writing || v->mark_owned || v->changed || v->open_files>0;
    v->mounted=false;
    v->owner=IO_STOP;
    ++v->session;
    current=NULL;
}
static bool bounded(Volume *v,u32 start,u32 count,Ownership owner) {
    return live(v) && v->owner==owner && !v->writing && count && start<v->io.count &&
           count<=v->io.count-start && count<=0x7fffff;
}
static bool get(Volume *v,u32 start,void *buffer,u32 count,Ownership owner) {
    if(!buffer || !bounded(v,start,count,owner)) return false;
    return v->io.read(v->io.user,start,buffer,count) || fault(v);
}
static bool put(Volume *v,u32 start,const void *buffer,u32 count,Ownership owner) {
    if(!buffer || !bounded(v,start,count,owner) || v->readonly || v->unsafe) return false;
    v->changed=true;
    v->writing=true;
    bool ok=v->io.write(v->io.user,start,buffer,count);
    v->writing=false;
    return (ok && live(v)) || fault(v);
}
/* Check the allocation maps while counting free clusters. FatFs normally
 * scans the first table once at mount. Its normal mount path does not check
 * a second copy, or consult the optional FAT32 active table index. */
static bool maps(Volume *v,FATFS *fs) {
    enum { BATCH=8 };
    static _Alignas(4) u8 primary[512*BATCH],spare[512*BATCH];
    bool wide=fs->fs_type==FS_FAT32;
    unsigned width=wide?4:2;
    u32 mask=wide?0x0fffffffu:0xffffu;
    if(!get(v,fs->volbase,primary,1,CAMERA_ACCESS) ||
       (uint64_t)fs->n_fatent*width>fs->fsize*512u || !fs->n_fats || fs->n_fats>2) return false;
    v->needs_check=(primary[wide?65:37]&1)!=0;
    if(wide && (primary[40]&128)) {
        unsigned active=primary[40]&15;
        if(active>=fs->n_fats) return false;
        fs->fatbase+=active*fs->fsize;
        fs->n_fats=1;
    }
    u32 count=0,free=0,offset=0;
    bool mirror=fs->n_fats==2;
    while(count<fs->n_fatent) {
        u32 remain=fs->n_fatent-count;
        u32 sectors=(remain-1)/(512/width)+1;
        if(sectors>BATCH) sectors=BATCH;
        u32 entries=sectors*(512/width);
        if(entries>remain) entries=remain;
        if(!get(v,fs->fatbase+offset,primary,sectors,CAMERA_ACCESS) ||
           (mirror && !get(v,fs->fatbase+fs->fsize+offset,spare,sectors,CAMERA_ACCESS))) return false;
        for(u32 j=0;j<entries;j++,count++) {
            u32 value=wide?read32(primary+4*j)&mask:read16(primary+2*j);
            if(!count) continue;
            if(count==1) {
                if(!(value&(wide?0x08000000:0x8000))) v->needs_check=true;
                if(!(value&(wide?0x04000000:0x4000))) v->readonly=v->needs_check=true;
                continue;
            }
            if(!value) ++free;
            if(mirror) {
                u32 other=wide?read32(spare+4*j)&mask:read16(spare+2*j);
                /* Ignore the reserved upper nibble and equivalent end markers.
                 * Never choose a winner or repair a map without owner review. */
                if(value!=other && (value<mask-7 || other<mask-7)) {
                    v->readonly=v->needs_check=true;
                    mirror=false;
                }
            }
        }
        offset+=sectors;
    }
    fs->free_clst=free;
    if(!v->readonly && !v->unsafe) fs->fsi_flag|=1;
    return true;
}

/* exFAT section 3.4. VolumeFlags and PercentInUse can change independently
 * of the checksum. Validate the main boot region before allowing any writes. */
static bool validate_volume(Volume *v) {
    const FATFS *fs=&filesystem;
    if(!fs->csize || fs->n_fatent<3 || fs->volbase>=v->io.count ||
       fs->fatbase<=fs->volbase || fs->database<=fs->fatbase || fs->database>=v->io.count ||
       (uint64_t)fs->fsize*fs->n_fats>fs->database-fs->fatbase ||
       fs->n_fatent-2>(v->io.count-fs->database)/fs->csize) return false;
    if(fs->fs_type==FS_FAT16 || fs->fs_type==FS_FAT32) return maps(v,&filesystem);
    if(fs->fs_type!=FS_EXFAT) return true;
    u8 p[512];
    u32 check=0;
    for(u32 i=0;i<12;i++) {
        if(!get(v,fs->volbase+i,p,1,CAMERA_ACCESS)) return false;
        if(!i) {
            if(!same(p+3,"EXFAT   ",8) || read32(p+76) ||
               read32(p+72)>v->io.count-fs->volbase || read32(p+80)<24 ||
               read16(p+510)!=0xaa55 || p[108]!=9 || p[109]>15 ||
               (read16(p+106)&1) || (fs->n_fatent+127u)/128u>fs->fsize) return false;
            v->needs_check=(p[106]&2)!=0;
            if(p[106]&4) v->readonly=true;
        }
        if(i==11) {
            for(unsigned k=0;k<512;k+=4) if(read32(p+k)!=check) return false;
        } else {
            for(unsigned k=0;k<512;k++) {
                if(!i && (k==106 || k==107 || k==112)) continue;
                check=((check>>1)|(check<<31))+p[k];
            }
        }
    }
    v->exfat=true;
    return true;
}
/* exFAT section 8.1. Persist our warning before the first write. Clear it
 * only after a filesystem commit and card sync. A lost card keeps the mark. */
static bool mark_volume(Volume *v,bool dirty) {
    u8 p[512];
    u32 boot=filesystem.volbase;
    if(!get(v,boot,p,1,CAMERA_ACCESS) || !same(p+3,"EXFAT   ",8) ||
       (read16(p+106)&7)!=(dirty?0:2)) return fault(v);
    p[106]^=2;
    if(!put(v,boot,p,1,CAMERA_ACCESS) || !flush(v)) return fault(v);
    v->mark_owned=dirty;
    return true;
}
static bool finish_changes(Volume *v) {
    return flush(v) && (!v->mark_owned || mark_volume(v,false));
}
bool storage_read(Volume *v,u32 first,void *buffer,u32 count) {
    return get(v,first,buffer,count,COMPUTER_ACCESS);
}
bool storage_write(Volume *v,u32 first,const void *buffer,u32 count) {
    return put(v,first,buffer,count,COMPUTER_ACCESS);
}
DSTATUS disk_status(BYTE d) {
    if(d || !live(current) || current->owner!=CAMERA_ACCESS) return STA_NOINIT|STA_NODISK;
    return current->readonly || current->unsafe?STA_PROTECT:0;
}
DSTATUS disk_initialize(BYTE d) { return disk_status(d); }
DRESULT disk_read(BYTE d,BYTE *p,LBA_t first,UINT n) {
    if(d || first>0xffffffffu) return RES_PARERR;
    return get(current,first,p,n,CAMERA_ACCESS)?RES_OK:RES_ERROR;
}
DRESULT disk_write(BYTE d,const BYTE *p,LBA_t first,UINT n) {
    if(d || first>0xffffffffu) return RES_PARERR;
    DSTATUS status=disk_status(d);
    if(status&STA_NOINIT) return RES_NOTRDY;
    if(status&STA_PROTECT) return RES_WRPRT;
    if(!p || !bounded(current,first,n,CAMERA_ACCESS)) return RES_PARERR;
    if(current->mounted && current->exfat) {
        if(!current->needs_check && !current->mark_owned && !mark_volume(current,true)) return RES_ERROR;
        /* An updated free-space percentage can be based on a cached boot sector. */
        if(first==filesystem.volbase) {
            if(n!=1 || !same(p+3,"EXFAT   ",8)) return RES_ERROR;
            u8 buf[512]; bytes(buf,p,512); buf[106]|=2;
            return put(current,first,buf,1,CAMERA_ACCESS)?RES_OK:RES_ERROR;
        }
    }
    return put(current,first,p,n,CAMERA_ACCESS)?RES_OK:RES_ERROR;
}
DRESULT disk_ioctl(BYTE d,BYTE op,void *p) {
    if(disk_status(d)&STA_NOINIT) return RES_NOTRDY;
    if(op==CTRL_SYNC) return finish_changes(current)?RES_OK:RES_ERROR;
    if(!p) return RES_PARERR;
    switch(op) {
        case GET_SECTOR_SIZE: *(WORD*)p=512; return RES_OK;
        case GET_SECTOR_COUNT: *(LBA_t*)p=current->io.count; return RES_OK;
        case GET_BLOCK_SIZE: *(DWORD*)p=1; return RES_OK;
        default: return RES_PARERR;
    }
}
DWORD get_fattime(void) {
    Clock t=current->clock;
    if(!clock_valid(t)) t=(Clock){.year=2000,.month=1,.day=1};
    return ((DWORD)(t.year-1980)<<25) | (t.month<<21) | (t.day<<16) | (t.hour<<11) | (t.minute<<5) | (t.second>>1);
}
