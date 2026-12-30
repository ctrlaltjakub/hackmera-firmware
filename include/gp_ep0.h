#ifndef HM_GP_EP0_H
#define HM_GP_EP0_H
#include "usb.h"

/* Default control endpoint. Call on the USB worker after an event is
 * acknowledged, never while a second driver owns the controller. */
typedef enum { EP_SETUP, EP_SENT, EP_RECEIVED, EP_TIMER, EP_RESET } GpEvent;
typedef enum { EP_IDLE, EP_READ, EP_WRITE, EP_READ_STATUS, EP_WRITE_STATUS, EP_REJECT } GpStage;
typedef enum { EP_IGNORED, EP_PENDING, EP_COMPLETE, EP_ADDRESS, EP_STALL } GpResult;
typedef struct {
    Usb *device;
    u32 since;
    GpStage stage;
    unsigned size,offset;
    bool short_end;
    int address;
    u8 request[8], data[512];
} GpControl;

/* A board with a dedicated control-only service may instead use step()
 * with its own handler on an exclusively owned, zeroed endpoint. The
 * handler receives exactly n OUT bytes in p->data, replies in that buffer
 * and may set p->address for deferred application on EP_ADDRESS. */
typedef int (*GpSetup)(void *ctx,GpControl *p,unsigned n);
GpResult gp_ep0_step(GpControl *p,GpEvent event,u32 milliseconds,GpSetup handle,void *ctx);
bool gp_ep0_begin(GpControl *p,Usb *device,bool owned);
GpResult gp_ep0_event(GpControl *p,GpEvent event,u32 milliseconds);
void gp_ep0_end(GpControl *p);
#endif
