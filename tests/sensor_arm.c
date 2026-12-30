#include "gp_sensor.h"
int exercise_arm(Reading *result,unsigned hz,unsigned owned,unsigned warm) {
    GpWire wire={hz,owned,false,warm};
    SensorBus sensor=gp_sensor(&wire);
    if(warm) return identify_one(&sensor,SP_ADDR,result);
    return identify_cold(&sensor,result);
}
