#ifndef HM_LAB_REPLAY_H
#define HM_LAB_REPLAY_H
#include "camera.h"

/* Detached state only. It has no hardware, runtime, jobs queue or media
 * references. Only ordinary firmware control logic is linked here. */
typedef struct {
    Camera camera;
    Keys keys;
    u32 ms;
    bool started;
} Replay;

bool replay_step(Replay *state,unsigned op,u16 value,u8 result[32]);
#endif
