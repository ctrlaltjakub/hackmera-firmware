#ifndef HM_GP_WATCHDOG_H
#define HM_GP_WATCHDOG_H
#include "base.h"

/* Standalone board only. Call after meaningful foreground progress,
 * never in an interrupt, wait loop or unbounded retry. No configuration. */
bool gp_watchdog_checkpoint(void);
#endif
