#ifndef HM_REMOTE_H
#define HM_REMOTE_H
#include "camera.h"

/* One serialized worker publishes the LCD and services the control endpoint.
 * Only the displayed 160x80 surface is ever copied to the USB snapshot. */
enum { REMOTE_INFO=0x55, REMOTE_PAGE, REMOTE_KEY, REMOTE_PAGES=50, REMOTE_BYTES=512 };
typedef enum {
    REMOTE_IDLE, REMOTE_PENDING, REMOTE_APPLIED, REMOTE_BUSY, REMOTE_CHANGED, REMOTE_LOCAL
} RemoteResult;
typedef struct {
    const u16 *lcd;
    u32 session,frame,clock,stamp,command,issued;
    Mode mode,expected;
    RemoteResult result;
    Button button;
    bool held,locked,valid,interrupted;
    u16 image[LCD_W*LCD_H];
} Remote;
void remote_reset(Remote *r);
int remote_control(Remote *r,const Camera *camera,const u8 setup[8],
                   const u8 *payload,u8 *reply,unsigned cap);
#endif
