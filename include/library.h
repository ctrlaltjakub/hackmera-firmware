#ifndef HM_LIBRARY_H
#define HM_LIBRARY_H
#include "storage.h"
#include "movie.h"
#include "ff.h"

enum { FILE_NUMBERS=10000, NUMBER_MASK=16383, CLIP_FLAG=16384, NAME_BYTES=24 };
typedef struct {
    Volume *volume;
    u32 session;
    FIL object;
    u32 digest;
    bool hashing;
} Source;
typedef struct {
    Volume *volume;
    u32 session,count;
    u16 next,items[FILE_NUMBERS*2];
    u8 occupied[(FILE_NUMBERS+7)/8];
    bool conflict;
} Library;
typedef struct {
    Source file;
    Movie movie;
    unsigned number;
    u32 flushed;
} Recorder;
bool library_folders(Volume *v);
bool library_scan(Library *l,Volume *v);
Notice library_photo(Library *l,const Shot *s,const u8 *raw,const u8 *pixels,u32 elapsed);
/* Completed baseline JPEG without EXIF. The same sidecar, exposure ID,
 * RAW writer and publication journal are used for both compression paths. */
Notice library_compressed(Library *l,const Shot *s,const u8 *raw,const u8 *file,u32 size,u32 elapsed);
bool library_open(Library *l,u32 item,Source *file,bool *movie);
bool library_delete(Library *l,u32 item);
bool library_clear(Library *l);
bool library_record(Library *l,Recorder *r,unsigned w,unsigned h);
bool library_checkpoint(Recorder *r);
bool library_stop(Library *l,Recorder *r);
bool library_recover(Library *l);
bool library_settings(Volume *v,Settings *s,u8 work[CFG_V2]);
bool library_read_fixed(Volume *v,const char *name,u8 *bytes,u32 n);
bool library_publish(Volume *v,const char *name,const u8 *prior,const u8 *data,u32 n);
bool library_seed(Volume *v,Settings *s,u8 work[CFG_V2]);
bool library_store(Volume *v,Settings *s);
bool source_close(Source *f);
Stream source_stream(Source *f);
#endif
