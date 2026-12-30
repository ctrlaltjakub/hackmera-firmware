#ifndef HACKMERA_MOVIE_H
#define HACKMERA_MOVIE_H
#include "media.h"
enum { AVI_START=512, AVI_LIMIT=0x7d000000u, MAX_PACKET=4*1024*1024 };
typedef struct {
    Stream file;
    u32 frames,samples,chunks,position,peak;
    u16 width,height;
    bool stopped,failed;
} Movie;
bool movie_start(Movie *m,Stream file,int width,int height);
bool movie_frame(Movie *m,const u8 *jpeg,u32 count);
bool movie_audio(Movie *m,const int16_t *samples,u32 count);
bool movie_finish(Movie *m);
bool movie_salvage(Movie *m,Stream file,u32 size);
#endif
