/* Synthetic laboratory board only. No addresses in this block belong to
 * a production hardware profile. Trust material exists for one test run. */
#ifndef HM_MACHINE_H
#define HM_MACHINE_H
#include "startup.h"
enum { MODEL_ID=0x31564d48, MODEL_BOARD=0xface, MODEL_PANEL=0x9109 };
static inline bool test_hardware(Hardware hw) {
    return hw.board==MODEL_BOARD && hw.sensor==0x140a &&
           hw.display==MODEL_PANEL && hw.flash_kib==2048;
}
#endif
