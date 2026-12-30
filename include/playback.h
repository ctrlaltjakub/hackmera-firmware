#ifndef HM_PLAYBACK_H
#define HM_PLAYBACK_H
#include "movie.h"

typedef struct {
    u32 arena[4096];
    Stream file;
    u16 *out;
    u32 pos,end,src_w,src_h,w,h,x,y;
} Decoder;
bool lcd_jpeg(Decoder *d,Stream f,u32 offset,u32 size,u16 pixels[VIEW_W*LCD_H]);

typedef struct {
    Stream file;
    u32 total,movi,end,index,entries,base,frames,samples,rate,scale;
    u32 video_next,audio_next,frame,remaining,audio_pos,previous;
    u32 cache_base,anchor;
    bool store_origin,pcm;
    u8 cache[1024];
} Timeline;
typedef enum { FRAME_FAILED, FRAME_DRAWN, FRAME_REPEAT, FRAME_DONE } FrameResult;
bool timeline_open(Timeline *t,Stream file,u32 size);
FrameResult timeline_frame(Timeline *t,Decoder *d,u16 *view);
int timeline_audio(Timeline *t,int16_t *samples,int capacity);
bool timeline_to(Timeline *t,u32 ms);
#endif
