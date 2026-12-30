/* Offline reset harness only, without an external boot header or driver.
 * The runner supplies a new test identity and copies the two virtual
 * banks across power cycles. The executable on disk is unassigned. */
#include "minimal.h"
#include "startup.h"
extern u8 __app_start[];
typedef struct {
    u32 identity,action;
    Examples e;
    MiniStore store;
} Fixture;
Fixture fixture={.identity=0xffffffffu};
static u8 incoming[FW_HEADER+MINI_CODE];
volatile u8 progress[6*MINI_RECORD];
volatile Update result;
volatile Interrupt irq_target;

__attribute__((noinline,noreturn)) void mini_stop(void) {
    for(;;) __asm__ volatile ("nop");
}
void boot_main(u32 clock,u32 watchdog) {
    Mini m={&fixture.store,&fixture.e,incoming,__app_start,progress,clock,watchdog,0,6,false,NULL};
    result=FW_UNKNOWN;
    if(fixture.identity!=0x314d4854 || fixture.action>2 ||
       (fixture.action==1 && !mini_init(&m))) {
        mini_note(&m,ENTER,FW_UNKNOWN,NULL,0);
    } else result=mini_run(&m,fixture.action==2);
    mini_stop();
}
