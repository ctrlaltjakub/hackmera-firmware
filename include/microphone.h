#ifndef HM_MICROPHONE_H
#define HM_MICROPHONE_H
#include "base.h"

typedef enum { PCM_16000, PCM_GP_144_DIV141 } MicrophoneRate;
enum { MIC_BLOCK=512, MIC_OUTPUT=514, MIC_RADIUS=12 };
typedef struct {
    int16_t history[MIC_RADIUS*4];
    unsigned pending,phase,position;
    bool started;
} Microphone;

/* Only for the measured 144 MHz / 64 / 141 capture path. Feed up to
 * MIC_BLOCK samples at a time. Flush once after the final recording block. */
unsigned microphone_feed(Microphone *p,const int16_t *src,unsigned n,int16_t *dest);
unsigned microphone_finish(Microphone *p,int16_t *dest);
#endif
