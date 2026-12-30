#ifndef HM_VIDEO_FRAME_H
#define HM_VIDEO_FRAME_H
#include "base.h"

/* A video frame uses the same workspace as one still. Its padded plane,
 * guarded entropy stream and exported packet all live in this allocation. */
enum { VIDEO_PLANE=1440*1088*3/2, VIDEO_SCAN=700*1024, VIDEO_GUARD=16384 };
typedef struct {
    _Alignas(32) u8 plane[VIDEO_PLANE];
    u8 prefix[VIDEO_GUARD+1024];
    union { u8 scan[VIDEO_SCAN]; u32 erase[VIDEO_SCAN/4]; };
    u8 suffix[VIDEO_GUARD];
} VideoFrame;
typedef enum { CLIP_1080, CAMERA_720, CAMERA_240, PHOTO_1080 } FrameMode;
typedef struct { const u8 *data; u32 bytes; } Packet;
#endif
