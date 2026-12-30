#ifndef HM_PROFILE_H
#define HM_PROFILE_H
#include "base.h"
/* Three snapshots from known, powered, initialized peripherals only. Time
 * is a relative sample in 100 Hz ticks. No USB, camera, media or flash API. */
enum { SAMPLE_BYTES=192, PROFILE_BYTES=1024, SAMPLE_COUNT=3, FIRST_SAMPLE=128 };
bool profile_sample(u8 *report,unsigned n,u32 ticks);
#endif
