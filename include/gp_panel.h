#ifndef HM_GP_PANEL_H
#define HM_GP_PANEL_H
#include "camera.h"

/* Orientation of the 160 by 80 framebuffer in the 80 by 160 scan order. */
typedef enum { PANEL_UNKNOWN, CW, CCW, TRANSPOSE, REVERSE_TRANSPOSE } Rotation;
typedef struct {
    u16 id;
    Rotation rotation;
    bool exclusive;
} GpPanel;
typedef enum { DISPLAY_OK, PROFILE_UNKNOWN, PINS_BUSY, BUS_BUSY, NO_RESPONSE } DisplayResult;
/* Display powered, 144 MHz GPIO profile and free-running timer required.
 * Three consistent 24-bit replies, or zero. Identity never selects a board. */
u32 gp_panel_read_id(bool exclusive);
/* Model 9109 only. The caller has already checked the full identity and
 * owns the powered, calibrated panel and configured, idle serial port.
 * Wake before starting timer A. Show only after the first complete frame. */
bool gp_panel_wake(GpPanel p,bool calibrated);
bool gp_panel_show(GpPanel p);
Rotation panel_pattern(const u16 converted[LCD_W*LCD_H]);
/* For an already powered and configured display only. The caller must own
 * the SPI interface throughout the synchronous transfer. */
DisplayResult gp_present(GpPanel p,const u16 pixels[LCD_W*LCD_H]);
#endif
