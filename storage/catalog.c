#include "library.h"

/* Only short camera names are included. Never let a host-provided path, long
 * filename alias or stale index select an unrelated item for removal. */
enum { JPEG, RAW, META, CLIP, JPG_PART, RAW_PART, META_PART, AVI_PART, COMMIT };
static const char *const paths[]={
    "DCIM/PICT0000.JPG","RAW/PICT0000.DNG","HMETA/PICT0000.HMR","DCIM/MOVI0000.AVI",
    "DCIM/PICT0000.HJT","RAW/PICT0000.HDT","HMETA/PICT0000.HMT","DCIM/MOVI0000.HVT","HMETA/PICT0000.HMC"
};
static void name(char path[NAME_BYTES],unsigned kind,unsigned n) {
    const char *s=paths[kind];
    int i=0;
    while(s[i]) { path[i]=s[i]; ++i; }
    path[i]=0;
    number(path+i-8,4,n);
}
static bool active(const Library *l) {
    return l && storage_local(l->volume) && l->session==l->volume->session;
}
static bool access_ok(const Source *s) {
    return s && s->volume && s->session==s->volume->session && storage_local(s->volume);
}
static bool write_bytes(void *user,const void *data,u32 n) {
    Source *s=user;
    UINT wrote=0;
    if(!access_ok(s) || f_write(&s->object,data,n,&wrote)!=FR_OK || wrote!=n) return false;
    const u8 *p=data;
    if(s->hashing) while(n--) s->digest=(s->digest^*p++)*16777619u;
    return true;
}
static bool read_bytes(void *user,void *data,u32 n) {
    Source *s=user;
    UINT got=0;
    return access_ok(s) && f_read(&s->object,data,n,&got)==FR_OK && got==n;
}
static bool move(void *user,u32 pos) {
    Source *s=user;
    return access_ok(s) && pos<=f_size(&s->object) && f_lseek(&s->object,pos)==FR_OK && f_tell(&s->object)==pos;
}
Stream source_stream(Source *s) { return (Stream){s,write_bytes,move,read_bytes}; }
static bool open_file(Volume *v,Source *s,const char *path,unsigned mode) {
    if(!storage_local(v) || ((mode&FA_WRITE) && !storage_writable(v))) return false;
    if(f_open(&s->object,path,mode)!=FR_OK) return false;
    s->volume=v; s->session=v->session;
    s->digest=0; s->hashing=false;
    v->open_files++;
    return true;
}
bool source_close(Source *s) {
    if(!s || !s->volume) return false;
    bool valid=access_ok(s);
    bool ok=valid && f_close(&s->object)==FR_OK;
    if(s->session==s->volume->session && s->volume->open_files) {
        s->volume->open_files--;
        if(!ok) s->volume->unsafe=true;
    }
    s->volume=NULL;
    return ok;
}
static bool read_file(Volume *v,const char *path,void *data,u32 n,bool exact) {
    Source s;
    if(!open_file(v,&s,path,FA_READ)) return false;
    bool ok=(!exact || f_size(&s.object)==n) && read_bytes(&s,data,n);
    return source_close(&s) && ok;
}
static bool create(Volume *v,Source *s,const char *path) {
    return open_file(v,s,path,FA_READ|FA_WRITE|FA_CREATE_NEW);
}
static bool put_file(Volume *v,const char *path,const void *data,u32 size) {
    Source s;
    if(!create(v,&s,path)) return false;
    bool ok=write_bytes(&s,data,size);
    return source_close(&s) && ok;
}
bool library_read_fixed(Volume *v,const char *name,u8 *out,u32 n) {
    return read_file(v,name,out,n,true);
}
bool library_publish(Volume *v,const char *name,const u8 *prior,const u8 *data,u32 n) {
    u8 actual[128];
    if(!storage_writable(v) || !name || !data || !n || n>sizeof actual) return false;
    if(prior && (!read_file(v,name,actual,n,true) || !same(prior,actual,n))) return false;
    Source f;
    if(!open_file(v,&f,name,(prior?FA_CREATE_ALWAYS:FA_CREATE_NEW)|FA_WRITE)) return false;
    bool ok=write_bytes(&f,data,n);
    return source_close(&f) && ok && storage_flush(v) && read_file(v,name,actual,n,true) && same(data,actual,n);
}
static bool matches_ascii(const char *s,const char *pattern,int n) {
    for(int i=0;i<n;i++) {
        char c=s[i];
        if(c>='a' && c<='z') c-=32;
        if(c!=pattern[i]) return false;
    }
    return true;
}
static int number_in(const char *s,bool movie) {
    if(!matches_ascii(s,movie?"MOVI":"PICT",4)) return -1;
    int n=0;
    for(int i=4;i<8;i++) {
        if(s[i]<'0' || s[i]>'9') return -1;
        n=n*10+s[i]-'0';
    }
    if(s[8]!='.' || !s[9] || !s[10] || !s[11] || s[12]) return -1;
    return n;
}
static bool folder(const char *path) {
    FRESULT result=f_mkdir(path);
    if(result==FR_OK) return true;
    FILINFO st;
    return result==FR_EXIST && f_stat(path,&st)==FR_OK && (st.fattrib&AM_DIR);
}
static bool dirs(void) {
    return folder("DCIM") && folder("SPIDCIM") && folder("RAW") && folder("HMETA");
}
bool library_folders(Volume *v) {
    return storage_writable(v) && dirs() && storage_flush(v);
}
static void occupy(Library *l,int n) {
    l->occupied[n>>3]|=1u<<(n&7);
    if(n>=l->next) l->next=n+1;
}
bool library_scan(Library *l,Volume *v) {
    if(!storage_local(v) || v->open_files) return false;
    clear(l,sizeof *l);
    l->volume=v; l->session=v->session;
    DIR dir;
    FILINFO info;
    FRESULT status=f_opendir(&dir,"DCIM");
    if(status==FR_NO_PATH || status==FR_NO_FILE) return true;
    if(status!=FR_OK) return false;
    while((status=f_readdir(&dir,&info))==FR_OK && *info.fname) {
        if(info.fattrib&(AM_DIR|AM_HID|AM_SYS)) continue;
        bool movie=matches_ascii(info.fname,"M",1);
        int n=number_in(info.fname,movie);
        if(n<0) continue;
        occupy(l,n);
        if(!matches_ascii(info.fname+9,movie?"AVI":"JPG",3) || !info.fsize || info.fsize>0xffffffffu) continue;
        if(l->count>=FILE_NUMBERS*2) { status=FR_INT_ERR; break; }
        l->items[l->count++]=(u16)n|(movie?CLIP_FLAG:0);
    }
    return f_closedir(&dir)==FR_OK && status==FR_OK;
}
static int reserve(Library *l) {
    if(!active(l) || !storage_writable(l->volume) || !dirs()) return -1;
    for(int i=0;i<FILE_NUMBERS;i++) {
        int n=(l->next+i)%FILE_NUMBERS;
        if(l->occupied[n>>3]&(1u<<(n&7))) continue;
        unsigned kind;
        for(kind=0;kind<=COMMIT;kind++) {
            char path[NAME_BYTES]; name(path,kind,n);
            FRESULT st=f_stat(path,NULL);
            if(st==FR_OK) break;
            if(st!=FR_NO_FILE) return -1;
        }
        if(kind>COMMIT) { occupy(l,n); return n; }
    }
    return -1;
}
bool library_open(Library *l,u32 item,Source *s,bool *movie) {
    if(!active(l) || item>=l->count) return false;
    u16 id=l->items[item];
    *movie=(id&CLIP_FLAG)!=0;
    char path[NAME_BYTES]; name(path,*movie?CLIP:JPEG,id&NUMBER_MASK);
    return open_file(l->volume,s,path,FA_READ);
}

/* Publish JPEG last. Keep the intent record until every file is in place.
 * After a power loss, only exact recorded byte sequences can be completed. */
enum { JOURNAL=36 };
static bool check_content(Volume *v,const char *path,u32 length,u32 hash) {
    Source s;
    if(!open_file(v,&s,path,FA_READ)) return false;
    bool ok=f_size(&s.object)==length;
    u8 buf[2048];
    u32 h=2166136261u;
    while(length && ok) {
        u32 n=length>sizeof buf?sizeof buf:length;
        ok=read_bytes(&s,buf,n);
        if(ok) for(u32 j=0;j<n;j++) h=(h^buf[j])*16777619u;
        length-=n;
    }
    return source_close(&s) && ok && hash==h;
}
static bool publish(Library *l,unsigned n,const u8 *intent,bool recover) {
    Volume *v=l->volume;
    if(!same(intent,"HMC1",4) || read32(intent+4)!=n ||
        read32(intent+32)!=fingerprint(intent,32) || !read32(intent+8) ||
        read32(intent+24)!=RECORD_SIZE) return false;
    char part[NAME_BYTES],final[NAME_BYTES];
    for(int k=META;k>=JPEG;k--) {
        u32 length=read32(intent+8+8*k),digest=read32(intent+12+8*k);
        if(!length && k==RAW) continue;
        name(part,JPG_PART+k,n); name(final,k,n);
        FILINFO stat;
        FRESULT result=f_stat(part,&stat);
        if(recover && result==FR_NO_FILE && check_content(v,final,length,digest)) continue;
        if(result!=FR_OK || stat.fsize!=length || f_stat(final,NULL)!=FR_NO_FILE ||
           (recover && !check_content(v,part,length,digest)) || f_rename(part,final)!=FR_OK) return false;
    }
    name(part,COMMIT,n);
    return f_unlink(part)==FR_OK && storage_flush(v);
}
static bool add_exif(Source *dst,const Shot *shot,const u8 *image,u32 n) {
    u8 prefix[JPEG_PREFIX]={0xff,0xd8,0xff,0xe1,(JPEG_EXIF+2)>>8,(JPEG_EXIF+2)&255};
    return write_exif(prefix+6,shot)==JPEG_EXIF && write_bytes(dst,prefix,sizeof prefix) &&
           write_bytes(dst,image+2,n-2);
}
static bool stage(Volume *v,unsigned id,unsigned kind,u8 *intent,const Shot *shot,const u8 *p,
                  u32 encoded,u32 ms) {
    Source s;
    char path[NAME_BYTES];
    name(path,JPG_PART+kind,id);
    if(!create(v,&s,path)) return false;
    s.hashing=true; s.digest=2166136261u;
    Stream out=source_stream(&s);
    unsigned w=shot->width,h=3*w/4;
    bool ok;
    if(kind==JPEG) ok=encoded?add_exif(&s,shot,p,encoded):write_jpeg(out,shot,p,w,h,1440,1080);
    else if(kind==RAW) ok=write_dng(out,shot,p);
    else {
        u8 meta[RECORD_SIZE];
        record(meta,shot,read32(intent+8),ms);
        ok=write_bytes(&s,meta,RECORD_SIZE);
    }
    store32(intent+8+kind*8,f_size(&s.object));
    store32(intent+12+kind*8,s.digest);
    return source_close(&s) && ok;
}
static Notice save(Library *l,const Shot *s,const u8 *raw,const u8 *pixels,u32 encoded,u32 elapsed) {
    if(!active(l) || !s || !pixels || (s->raw && !raw)) return WRITE_ERROR;
    int id=reserve(l);
    if(id<0) return storage_writable(l->volume)?NO_SPACE:WRITE_ERROR;
    u8 j[JOURNAL]={0};
    bytes(j,"HMC1",4); store32(j+4,id);
    Volume *v=l->volume;
    if(!stage(v,id,JPEG,j,s,pixels,encoded,elapsed) ||
        (s->raw && !stage(v,id,RAW,j,s,raw,0,elapsed)) ||
        !stage(v,id,META,j,s,NULL,0,elapsed)) return WRITE_ERROR;
    store32(j+32,fingerprint(j,32));
    char path[NAME_BYTES]; name(path,COMMIT,id);
    if(!put_file(v,path,j,sizeof j) || !publish(l,id,j,false)) return WRITE_ERROR;
    l->items[l->count++]=id;
    return OK;
}
Notice library_photo(Library *l,const Shot *s,const u8 *raw,const u8 *pixels,u32 elapsed) {
    return save(l,s,raw,pixels,0,elapsed);
}
Notice library_compressed(Library *l,const Shot *s,const u8 *raw,const u8 *file,u32 size,u32 elapsed) {
    if(!file || size<8 || size>MAX_PACKET || read32(file)!=0xdbffd8ff ||
       read16(file+size-2)!=0xd9ff) return WRITE_ERROR;
    return save(l,s,raw,file,size,elapsed);
}
bool library_delete(Library *l,u32 item) {
    if(!active(l) || item>=l->count || !storage_writable(l->volume) || l->volume->open_files) return false;
    unsigned id=l->items[item], n=id&NUMBER_MASK;
    bool movie=(id&CLIP_FLAG)!=0,paired=false,metadata=false;
    char path[NAME_BYTES],raw[NAME_BYTES],side[NAME_BYTES];
    name(path,movie?CLIP:JPEG,n);
    FILINFO entry;
    if(f_stat(path,&entry)!=FR_OK || (entry.fattrib&(AM_DIR|AM_RDO)) || !entry.fsize || entry.fsize>0xffffffffu) return false;
    if(!movie) {
        u8 meta[RECORD_SIZE],header[DNG_HEADER];
        name(raw,RAW,n);name(side,META,n);
        metadata=read_file(l->volume,side,meta,sizeof meta,true) && same(meta,"HMR1",4) &&
            read32(meta+4)==fingerprint(meta+8,92) && read32(meta+8)==entry.fsize &&
            meta[16]<28 && meta[18]<=1 && meta[19]<=1;
        FILINFO details;
        paired=metadata && meta[18] && f_stat(raw,&details)==FR_OK && details.fsize<=0xffffffffu &&
            read_file(l->volume,raw,header,sizeof header,false) && matching_raw(meta,entry.fsize,header,details.fsize);
        if(paired && details.fsize==DNG_HEADER+RAW_WIDTH*RAW_HEIGHT*2) {
            u8 jpeg[JPEG_PREFIX];
            paired=read_file(l->volume,path,jpeg,sizeof jpeg,false) && matches_exposure(jpeg,header);
        }
    }
    if(f_unlink(path)!=FR_OK) return false;
    bool ok=!paired || f_unlink(raw)==FR_OK;
    if(ok && metadata) ok=f_unlink(side)==FR_OK;
    --l->count;
    for(u32 i=item;i<l->count;i++) l->items[i]=l->items[i+1];
    return ok && storage_flush(l->volume);
}
bool library_clear(Library *l) {
    if(!active(l)) return false;
    while(l->count) if(!library_delete(l,l->count-1)) return false;
    return true;
}

bool library_record(Library *l,Recorder *r,unsigned w,unsigned h) {
    if(!active(l) || l->volume->open_files) return false;
    int id=reserve(l);
    if(id<0) return false;
    char path[NAME_BYTES]; name(path,AVI_PART,id);
    if(!create(l->volume,&r->file,path)) return false;
    r->number=id; r->flushed=0;
    if(movie_start(&r->movie,source_stream(&r->file),w,h) &&
       f_sync(&r->file.object)==FR_OK) return true;
    source_close(&r->file);
    return false;
}
bool library_checkpoint(Recorder *r) {
    if(!access_ok(&r->file) || r->movie.failed || r->movie.stopped) return false;
    if(r->movie.position-r->flushed<524288) return true;
    if(f_sync(&r->file.object)!=FR_OK) return false;
    r->flushed=r->movie.position;
    return true;
}
static bool finish_clip(Library *l,Recorder *r,bool salvage) {
    Source *f=&r->file;
    char path[NAME_BYTES],target[NAME_BYTES];
    name(path,AVI_PART,r->number); name(target,CLIP,r->number);
    bool ok=salvage?(f_size(&f->object)<=0x7fffffffu &&
        movie_salvage(&r->movie,source_stream(f),f_size(&f->object))):movie_finish(&r->movie);
    if(ok && salvage) {
        u32 length=r->movie.position+8+16*r->movie.chunks;
        ok=move(f,length) && f_truncate(&f->object)==FR_OK;
    }
    if(!source_close(f) || !ok || f_stat(target,NULL)!=FR_NO_FILE || f_rename(path,target)!=FR_OK) return false;
    if(!salvage) l->items[l->count++]=r->number|CLIP_FLAG;
    return storage_flush(l->volume);
}
bool library_stop(Library *l,Recorder *r) {
    if(!active(l) || !access_ok(&r->file) || r->file.volume!=l->volume) return false;
    return finish_clip(l,r,false);
}
static bool recover_id(Library *l,unsigned id,bool clip) {
    char path[NAME_BYTES];
    name(path,clip?AVI_PART:COMMIT,id);
    if(clip) {
        Recorder r={.number=id};
        char final[NAME_BYTES]; name(final,CLIP,id);
        if(f_stat(final,NULL)!=FR_NO_FILE ||
           !open_file(l->volume,&r.file,path,FA_READ|FA_WRITE)) return false;
        return finish_clip(l,&r,true);
    }
    u8 j[JOURNAL];
    return read_file(l->volume,path,j,sizeof j,true) && publish(l,id,j,true);
}
bool library_recover(Library *l) {
    if(!active(l) || !storage_writable(l->volume) || l->volume->open_files) return false;
    bool conflict=false;
    for(int clip=0;clip<=1;clip++) {
        DIR d;
        FILINFO info;
        FRESULT st=f_opendir(&d,clip?"DCIM":"HMETA");
        if(st==FR_NO_PATH || st==FR_NO_FILE) continue;
        if(st!=FR_OK) return false;
        /* Close the directory before any rename changes its entries. */
        u8 pending[(FILE_NUMBERS+7)/8]={0};
        while((st=f_readdir(&d,&info))==FR_OK && *info.fname) {
            if(info.fattrib&(AM_DIR|AM_RDO|AM_HID|AM_SYS)) continue;
            int id=number_in(info.fname,clip);
            if(id>=0 && matches_ascii(info.fname+9,clip?"HVT":"HMC",3)) pending[id>>3]|=1u<<(id&7);
        }
        if(f_closedir(&d)!=FR_OK || st!=FR_OK) return false;
        for(int id=0;id<FILE_NUMBERS;id++) if(pending[id>>3]&(1u<<(id&7))) {
            if(!recover_id(l,id,clip)) conflict=true;
            if(!storage_writable(l->volume)) return false;
        }
    }
    if(!library_scan(l,l->volume)) return false;
    l->conflict=conflict;
    return !conflict;
}

static const char *const states[2]={"HMST0.DAT","HMST1.DAT"};
static const char *const configs[2]={"HMSET0.CFG","HMSET1.CFG"};
static bool native_settings(Volume *v,Settings *s,u8 *work) {
    bool found=false;
    for(unsigned i=0;i<2;i++) {
        FILINFO info;
        FRESULT st=f_stat(configs[i],&info);
        if(st==FR_NO_FILE) continue;
        if(st!=FR_OK) return false;
        found=true;
        if(info.fsize!=CFG_V1 && info.fsize!=CFG_V2) continue;
        if(!read_file(v,configs[i],work,info.fsize,true)) return false;
        if(work[19] || work[20]!=1 || work[22]!=1 || (work[21]&1)!=i) continue;
        u8 distance=work[21]-s->revision;
        if(s->config_slot && distance!=1) {
            if(distance!=255 && read32(work+4)==fingerprint(work+8,info.fsize-8)) return false;
            continue;
        }
        if(settings_import(s,work,info.fsize)) s->config_slot=i+1;
    }
    return !found || s->config_slot;
}
bool library_seed(Volume *v,Settings *s,u8 work[CFG_V2]) {
    if(!storage_writable(v) || s->config_slot || f_stat(configs[0],NULL)!=FR_NO_FILE ||
       f_stat(configs[1],NULL)!=FR_NO_FILE || !settings_export(s,work,0)) return false;
    u32 expected=read32(work+4);
    if(!put_file(v,configs[0],work,CFG_V2) || !storage_flush(v) ||
       !read_file(v,configs[0],work,CFG_V2,true) || expected!=read32(work+4) ||
       !settings_import(s,work,CFG_V2)) return false;
    s->config_slot=1;
    return true;
}
bool library_settings(Volume *v,Settings *s,u8 work[CFG_V2]) {
    if(!storage_local(v)) return false;
    settings_init(s);
    if(!native_settings(v,s,work)) return false;
    FILINFO info;
    FRESULT st;
    if(!s->config_slot) {
        const char *legacy="HACKMERA.DAT";
        st=f_stat(legacy,&info);
        if(st==FR_NO_FILE) {
            legacy="HMPREV.TMP";
            st=f_stat(legacy,&info);
        }
        if(st!=FR_NO_FILE && (st!=FR_OK || info.fsize>CFG_V2 || !read_file(v,legacy,work,info.fsize,true) ||
           !settings_import(s,work,info.fsize))) return false;
    }
    for(int slot=0;slot<2;slot++) {
        st=f_stat(states[slot],&info);
        if(st==FR_NO_FILE) continue;
        if(st!=FR_OK || info.fsize>SAVED_BYTES || !read_file(v,states[slot],work,info.fsize,true)) return false;
        settings_restore(s,work,info.fsize);
    }
    return true;
}
bool library_store(Volume *v,Settings *s) {
    if(!storage_writable(v)) return false;
    u8 saved[SAVED_BYTES],actual[SAVED_BYTES];
    settings_save(s,saved);
    u32 gen=read32(saved+12);
    const char *dest=states[gen&1];
    FILINFO info;
    FRESULT st=f_stat(dest,&info);
    if(st!=FR_NO_FILE) {
        if(st!=FR_OK || info.fsize>SAVED_BYTES ||
           !read_file(v,dest,actual,info.fsize,true) ||
           !(info.fsize==0 || (info.fsize==28 && same(actual,"HMS1",4)) ||
            (info.fsize==SAVED_BYTES && same(actual,"HMS2",4)))) return false;
    }
    Source file;
    if(!open_file(v,&file,dest,FA_CREATE_ALWAYS|FA_WRITE)) return false;
    bool ok=write_bytes(&file,saved,SAVED_BYTES);
    if(!source_close(&file) || !ok || !read_file(v,dest,actual,SAVED_BYTES,true) ||
       !same(saved,actual,SAVED_BYTES)) return false;
    s->generation=gen;
    return true;
}
