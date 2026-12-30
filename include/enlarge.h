#ifndef HM_ENLARGE_H
#define HM_ENLARGE_H
#include "video_frame.h"

enum { PRINT_W=1440, PRINT_H=1080 };

/* Reuse the developer's scratch allocation once colour processing is done. */
typedef struct { u16 left,right,weight; } Blend;
typedef struct {
    Blend column[PRINT_W+PRINT_W/2];
    u8 output[PRINT_W*3];
} Enlargement;

bool enlarge_still(VideoFrame *frame,unsigned source_width,Enlargement *work);
#endif
