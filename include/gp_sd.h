#ifndef HM_GP_SD_H
#define HM_GP_SD_H
#include "sd.h"

/* Configure pins and enable this channel's clock in board startup first.
 * Startup requires exclusive ownership and a disabled, idle controller.
 * ticks_us must be monotonic modulo 2^32. No SD interrupts or DMA in this port. */
typedef struct {
    void *user;
    u32 (*ticks_us)(void *);
    bool (*inserted)(void *);
    u32 clock_hz;
    unsigned channel;
} GpSlot;
SdBus gp_sd(GpSlot *slot,unsigned wires,u32 rate_limit);
/* Only after closing and synchronizing the sole local volume. */
bool gp_sd_end(GpSlot *slot,SdCard *card);
#endif
