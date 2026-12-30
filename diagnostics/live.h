#ifndef HM_LAB_H
#define HM_LAB_H
#include "replay.h"
/* Private lab service, never linked into the release firmware. One short
 * IN packet per named query. There are no write requests or addresses. */
enum {
    LAB_BYTES=60, LAB_TAG=0x484d, LAB_LIFETIME=45*60*100,
    LAB_PING=0x70, LAB_POWER, LAB_KEYS, LAB_DISPLAY, LAB_TIMING,
    LAB_TONE, LAB_SOUND, LAB_SHUTTER, LAB_END, LAB_SCENE, LAB_SAMPLE, LAB_RESULT,
    LAB_RENDER, LAB_PIXELS
};
typedef struct {
    u32 ticket[2];
    u32 start,sequence;
    bool enabled;
    _Alignas(4) u8 reply[LAB_BYTES];
    Replay replay;
    bool rendered;
    u16 screen[LCD_W*LCD_H];
} Lab;
bool lab_open(Lab *lab,const u8 ticket[8],u32 tick);
bool lab_request(Lab *lab,const u8 setup[8],u32 tick);
#endif
