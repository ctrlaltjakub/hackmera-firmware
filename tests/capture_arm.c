#include "gp_capture.h"

static GpCapture driver;
static u32 elapsed,owned_count;
static unsigned fault;
static u32 millis(void *user) {
    (void)user;
    if(fault!=4) elapsed++;
    return elapsed;
}
static bool exclusive(void *user) {
    (void)user;
    return fault!=1 && !(fault==3 && ++owned_count>4);
}
unsigned exercise_arm(unsigned action,unsigned scenario) {
    if(action==0) {
        fault=scenario;
        elapsed=0xfffffffb; /* wrap inside the first request */
        owned_count=0;
        driver=(GpCapture){NULL,millis,exclusive,scenario==2?OMNIVISION_9732:SUPERPIX_140A,
                           scenario==5?0xffffffffu:0,false};
    }
    const u8 *src=(const u8 *)(uintptr_t)0x112233;
    u32 serial=driver.serial;
    CaptureResult rc=gp_receive(&driver,&src);
    if(rc) {
        if(src || driver.serial!=serial) return 98;
        if(driver.stopped && gp_receive(&driver,&src)!=GP_UNQUALIFIED) return 99;
    } else {
        u32 next=(serial==0xffffffffu)?1:serial+1;
        if((uintptr_t)src!=GP_RAW_START || driver.stopped || driver.serial!=next) return 97;
    }
    return rc;
}
