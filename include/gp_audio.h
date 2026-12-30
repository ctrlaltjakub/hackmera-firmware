#ifndef HM_GP_AUDIO_H
#define HM_GP_AUDIO_H
#include "base.h"

/* Fixed audio-only reservation in the ARM model. A transfer is 32 ms
 * at the nominal rate. Only the foreground may touch the PCM samples. */
enum { SOUND_SAMPLES=512,SOUND_SLOTS=8,SOUND_BASE=0x580000 };
typedef enum { SOUND_OFF, SOUND_PRIMED, SOUND_ON, SOUND_FAULT } SoundState;
typedef struct {
    void *user;
    /* Includes the clocks, IRQ reservation, DMA channel zero, audio mode,
     * signed 16-bit layout, dedicated RAM and exclusive route ownership. */
    bool (*owned)(void *,bool recording);
    u32 (*milliseconds)(void *);
    bool recording;
} GpSoundBoard;
typedef struct {
    GpSoundBoard board;
    volatile SoundState state;
    volatile u32 retired,supplied,last;
    u32 mode,route;
} GpSound;

/* Zero-initialize before first use. Call prepare and start with the DMA
 * interrupt masked. For playback, supply at least two blocks in between.
 * On a fault, discard the stream. Never recycle unconfirmed DMA storage. */
bool gp_sound_prepare(GpSound *,GpSoundBoard board);
bool gp_sound_start(GpSound *);
bool gp_sound_play(GpSound *,const int16_t block[SOUND_SAMPLES]);
bool gp_sound_record(GpSound *,int16_t block[SOUND_SAMPLES]);
bool gp_sound_service(GpSound *); /* foreground watchdog */
bool gp_sound_interrupt(GpSound *); /* fixed work, no filesystem calls */
bool gp_sound_end(GpSound *); /* mask the interrupt first */
#endif
