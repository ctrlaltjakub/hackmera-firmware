#ifndef HM_STARTUP_SURVEY_H
#define HM_STARTUP_SURVEY_H
#include "minimal.h"
#if !defined(MINI_SURVEY_TEST) || !defined(MINI_BATTERY_TEST) || !defined(MINI_CHAIN_TEST) || defined(MINI_USB_TEST)
#error "Passive survey only. Never link the USB transport or an installed OS."
#endif
enum { SURVEY_ROWS=14, SURVEY_BYTES=512 };
typedef u8 Observation[SURVEY_BYTES];
u32 survey_time(void);
bool survey_record(unsigned index);
bool survey_media(const u8 *key,Observation rows[SURVEY_ROWS]);
bool survey_connected(void);
#endif
