/* Desktop-only comparison. No USB permissions, sensor or storage needed. */
#include "live.h"

/* Pure arithmetic operations only. Never invoke a physical sampler on host. */
bool reference_query(unsigned op,unsigned arg,u8 result[32]) {
    if(op<LAB_TONE || op>LAB_SHUTTER || arg>65535) return false;
    Lab lab;
    const u8 ticket[8]={4};
    const u8 setup[8]={0xc0,op,arg,arg>>8,LAB_TAG&255,LAB_TAG>>8,LAB_BYTES,0};
    if(!lab_open(&lab,ticket,0) || !lab_request(&lab,setup,1)) return false;
    bytes(result,lab.reply+24,32);
    return true;
}

static Replay isolated;

bool reference_step(unsigned op,u16 value,u8 result[32]) {
    return replay_step(&isolated,op,value,result);
}
bool reference_draw(u16 *lcd) {
    if(!isolated.started) return false;
    draw(&isolated.camera,lcd,NULL);
    return true;
}
