#include "profile.h"
#include "gp_nor.h"
#include "gp_tick.h"
#include "gp_panel.h"
#include "gp_watchdog.h"
#include "gp_sensor.h"

/* Placeholder in the test stage itself. The test runner supplies every
 * byte in memory only. The build on disk always fails this gate. */
typedef struct {
    u32 identity;
    Hardware hardware;
    u8 key[32];
} Provision;
_Static_assert(sizeof(Provision)==44, "test provisioning");
const volatile Provision provision={.identity=0xffffffffu};
static GpNor memory;
static u8 key[32];
static Banks reader;
static unsigned progress;

static bool read_program(void *user,unsigned bank,u32 offset,void *out,u32 n) {
    (void)user;
    if(!reader.read(reader.user,bank,offset,out,n)) return false;
    progress+=n;
    if(progress<32768) return true;
    progress=0;
    return gp_watchdog_checkpoint();
}

bool board_prepare(Loader *target) {
    Hardware hw=provision.hardware;
    if(provision.identity!=MODEL_ID || !test_hardware(hw)) return false;
    bool empty=true,erased=true;
    for(unsigned i=0;i<sizeof key;i++) {
        key[i]=provision.key[i];
        if(key[i]) empty=false;
        if(key[i]!=255) erased=false;
    }
    if(empty || erased) return false;
    if(!gp_watchdog_checkpoint() || !gp_fine_begin(true)) return false;
    /* Model only. The first reply byte is an explicit test assumption.
     * The legacy camera exposes only the low 16 bits after startup. */
    if(gp_panel_read_id(true)!=hw.display) return false;
    GpWire wire={144000000,true,false,false};
    SensorBus sensor=gp_sensor(&wire);
    Reading observed[2];
    if(identify_cold(&sensor,observed)!=SUPERPIX_140A ||
       !gp_nor_begin(&memory,true)) return false;
    if(!gp_watchdog_checkpoint()) return false;
    reader=gp_bank_reader(&memory);
    target->banks=(Banks){.read=read_program};
    target->trust=(Trust){hw,key,true};
    return true;
}
