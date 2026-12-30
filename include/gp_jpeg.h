#ifndef HM_GP_JPEG_H
#define HM_GP_JPEG_H
#include "video_frame.h"

typedef struct {
    void *user;
    u32 (*milliseconds)(void *);
    bool (*owns)(void *,const VideoFrame *);
    bool stopped;
} GpJpeg;

/* Model qualification only. The caller must own the complete controller
 * and its clocks, interrupt line, cache and frame memory. Do not start
 * another job while a returned packet is in use, including by USB. */
bool gp_encode(GpJpeg *p,VideoFrame *work,FrameMode mode,Packet *out);
#endif
