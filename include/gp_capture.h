#ifndef HM_GP_CAPTURE_H
#define HM_GP_CAPTURE_H
#include "media.h"
#include "sensor.h"

/* Firmware linker reservation, independent of the camera's working memory.
 * No host-supplied address or dimensions. The entire window stays dedicated
 * for the whole boot, including after a timeout. */
enum {
    GP_RAW_START=0x600000, GP_RAW_STRIDE=RAW_WIDTH*10/8, GP_PAD_ROWS=8,
    GP_RAW_EXTENT=GP_RAW_STRIDE*(RAW_HEIGHT+GP_PAD_ROWS), GP_GUARD=65536,
    GP_RAW_LO=GP_RAW_START-GP_GUARD, GP_RAW_HI=GP_RAW_START+GP_RAW_EXTENT+GP_GUARD
};
typedef enum {
    GP_CAPTURE_OK, GP_UNQUALIFIED, GP_UNPARKED, GP_CACHE_ERROR, GP_NO_FRAME,
    GP_OVERFLOW, GP_CHANGED, GP_INCOMPLETE, GP_OVERRUN, GP_LATE
} CaptureResult;
typedef struct {
    void *user;
    u32 (*milliseconds)(void *);
    bool (*owned)(void *); /* live profile, stream, reserved RAM, cache and interrupt ownership */
    SensorKind sensor;
    u32 serial;
    bool stopped;
} GpCapture;

/* Lab qualification path for a streaming, parked SP140A only. Assumes
 * initialization already succeeded. One bounded acquisition per request.
 * On error no pointer is returned and a failed transfer quarantines RAM. */
CaptureResult gp_receive(GpCapture *port,const u8 **packed);
#endif
