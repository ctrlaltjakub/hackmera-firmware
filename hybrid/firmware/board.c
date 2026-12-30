/* Only a running v008 camera. The loader calls us inside the mount task
 * before the other card modifications, including the factory restore path. */
#define PROFILE 8
#define HYBRID_RUNNING
#include "identity_bus.h"

static unsigned panel(void) {
    return *(const volatile u16 *)0x107dfa;
}

int hm_board_matches(void) {
    if(!valid() || absent() || panel()!=0x9109 || !bus_matches()) return 0;
    u32 context[4];
    bytes(context,(const u8*)CONTEXT,sizeof context);
    context[3]=128;
    SensorBus bus;
    bus.user=context;
    bus.get=read_address;
    bus.select_sp_page=bank;
    Reading reading;
    return identify_one(&bus,SP_ADDR,&reading)==SUPERPIX_140A &&
        reading.status==MATCH && reading.original_page==reading.last_page &&
        panel()==0x9109 && !absent();
}
