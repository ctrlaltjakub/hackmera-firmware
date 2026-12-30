#ifndef HM_TEST_RESTART_H
#define HM_TEST_RESTART_H
#include "minimal.h"
/* Private lab session. The caller must own USB and close local storage.
 * True only after a fully acknowledged, current restart request. */
bool mini_link(const Mini *m,unsigned result,unsigned next,bool safe,u32 (*now)(void *));
#endif
