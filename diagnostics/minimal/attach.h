#ifndef HM_TEST_ATTACH_H
#define HM_TEST_ATTACH_H
#include "base.h"

/* Standalone emulator only. All calls occur with interrupts held. */
bool test_attach(bool resume);
bool test_bus_reset(void);
#endif
