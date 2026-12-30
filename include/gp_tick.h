#ifndef HM_GP_TICK_H
#define HM_GP_TICK_H
#include "base.h"

/* Reset path only. Both interrupt classes must be masked on entry. */
bool gp_fine_begin(bool exclusive);
/* Stop only the polling-only first stage's own fine timer. */
bool gp_fine_end(void);
bool gp_tick_begin(void);
bool gp_tick_accept(void);
void gp_tick_block(void);
bool gp_tick_wait(const volatile u32 *ticks,u32 previous);
#endif
