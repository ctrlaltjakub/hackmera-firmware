#ifndef HACKMERA_MEDIA_H
#define HACKMERA_MEDIA_H
#include "camera.h"

enum { SENSOR_BYTES=1152000, RAW_WIDTH=1280, RAW_HEIGHT=720, DNG_HEADER=1024, RECORD_SIZE=100, JPEG_EXIF=430, JPEG_PREFIX=JPEG_EXIF+6 };
typedef struct {
    void *context;
    bool (*write)(void *,const void *,u32);
    bool (*seek)(void *,u32);
    bool (*read)(void *,void *,u32);
} Stream;
typedef struct {
    Clock time;
    const Settings *settings;
    unsigned width;
    u8 battery,profile;
    bool raw,flash;
    u32 identity[4];
} Shot;
void shutter(Shot *shot,const Camera *camera,u8 profile,bool dark);
bool develop(Shot *shot,const u8 *raw,u8 *gp,Scratch *scratch);
enum { PREVIEW_W=224,PREVIEW_H=168,PREVIEW_SIZE=PREVIEW_W*PREVIEW_H*3/2 };
bool compose_preview(const Settings *settings,u8 *gp,u16 *view,Scratch *scratch);
void apply_stamp(const Shot *shot,u8 *gp,unsigned width,unsigned height,bool video);
void record(u8 meta[RECORD_SIZE],const Shot *shot,u32 jpeg_size,u32 elapsed);
bool matching_raw(const u8 meta[RECORD_SIZE],u32 jpeg_size,const u8 *dng,u32 dng_len);
bool matches_exposure(const u8 *jpeg,const u8 *dng);
bool write_dng(Stream out,const Shot *shot,const u8 *raw);
unsigned write_exif(u8 *out,const Shot *shot);
bool write_jpeg_scaled(Stream out,const Shot *shot,const u8 *gp,int w,int h,int dw,int dh,unsigned scale);
bool write_jpeg(Stream out,const Shot *shot,const u8 *gp,int w,int h,int dst_w,int dst_h);
#endif
