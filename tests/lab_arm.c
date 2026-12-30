/* Recorded input, simulated bus. No control request reaches a real device. */
#include "live.h"
#include "profile.h"
#include "gp_inputs.h"

static Lab lab;
unsigned exercise_arm(unsigned action,u8 *buffer,unsigned value) {
    switch(action) {
        case 0:
            return lab_open(&lab,buffer,value);
        case 1:
            if(!lab_request(&lab,buffer,value)) return 0;
            bytes(buffer,lab.reply,LAB_BYTES);
            return 1;
        case 2:
            return profile_sample(buffer,0,value);
        case 3: {
            GpInputs inputs=gp_inputs();
            return inputs.buttons | ((unsigned)inputs.external_power<<KEYS);
        }
        case 4:
            return profile_sample(buffer,3,value);
        default: return 0;
    }
}
