#ifndef HACKMERA_SENSOR_H
#define HACKMERA_SENSOR_H
#include "base.h"

enum { SP_ADDR=0x3c, OV_ADDR=0x36, SP_ID=0x140a, OV_ID=0x9732 };
typedef enum { UNIDENTIFIED, SUPERPIX_140A, OMNIVISION_9732 } SensorKind;
typedef enum { INCOMPLETE, NO_REPLY, WRONG_PAGE, UNSTABLE, OTHER_ID, MATCH, RESTORE_FAILED, AMBIGUOUS } IdResult;
enum { SENSOR_ABSENT=-1, SENSOR_IO_ERROR=-2 };
typedef struct {
    void *user;
    /* Address is seven bits. Return one byte, SENSOR_ABSENT after a
     * clean address refusal, or SENSOR_IO_ERROR for any other fault.
     * Only the two documented register widths are requested. */
    int (*get)(void *user,unsigned address,unsigned width,unsigned reg);
    /* Optional. Only for a known, already running banked sensor. Cold
     * detection has no permission to change even the volatile page. */
    bool (*select_sp_page)(void *user,unsigned page);
} SensorBus;
typedef struct {
    u16 pairs[3];
    u8 address,original_page,last_page,status;
} Reading;
SensorKind identify_one(SensorBus *bus,unsigned addr,Reading *reading);
SensorKind identify_cold(SensorBus *bus,Reading out[2]);
#endif
