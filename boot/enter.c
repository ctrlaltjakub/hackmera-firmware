#include "startup.h"
#include "gp_initial.h"
extern u8 __app_start[];
Interrupt volatile irq_target;
volatile Update boot_result;
static Handoff link;

void boot_main(u32 clock,u32 watchdog) {
    boot_result=FW_UNKNOWN;
    if(!gp_entry_expected(clock,watchdog)) return;
    link.abi=BOOT_ABI;
    link.irq=&irq_target;
    if(!board_prepare(&link.loader)) return;
    Update result=boot_load_best(&link.loader,true,&link.running,__app_start,FW_MAX);
    boot_result=result;
    if(result==FW_OK) {
        typedef void (*Entry)(const Handoff *);
        Entry start=(Entry)(uintptr_t)__app_start;
        start(&link);
        /* A returned control transfer cannot become a successful boot. */
        boot_result=FW_TEST_FAILED;
    }
}
