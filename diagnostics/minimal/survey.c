/* Observe a signed restart sequence with no USB driver. The power input
 * can change while waiting. The storage session starts only after cable
 * detection and finishes before the parent may initialize USB. */
#include "survey.h"
#include "startup.h"
#include "early.h"
#include "binding.h"
#include "gp_tick.h"
#include "gp_watchdog.h"

extern u8 __app_start[];
extern bool next_start(const Mini *m,unsigned tail);
volatile Interrupt irq_target;
struct {
    u32 identity,action;
    Examples e;
} assignment={.identity=0xffffffffu};
static u8 incoming[FW_HEADER+MINI_CODE];
static volatile u8 progress[6*MINI_RECORD];

/* Outside the ordinary work area cleared by reset.S. Initialize everything
 * on the first entry. The binding is supplied by the signed file loader.
 * No host-provided addresses or operation selectors. */
typedef struct {
    MiniStore banks;
    Observation rows[SURVEY_ROWS];
    u32 completed,check;
} Session;
static Session run __attribute__((section(".retained")));
static u32 turn=1;
static bool connected;
bool survey_connected(void) { return connected; }

static u32 reg(u32 addr) {
    return *(const volatile u32 *)(uintptr_t)addr;
}
static u32 input(void) { return reg(0xd0000068); }
static u32 digest(void) {
    return fingerprint((const u8 *)&run,offsetof(Session,check));
}
static void group(u8 *out,u32 base,const u16 offsets[],unsigned n) {
    for(unsigned i=0;i<n;++i) store32(out+4*i,reg(base+offsets[i]));
}
#define TAKE(pos,base,fields) group(p+(pos),base,fields,sizeof(fields)/sizeof(fields[0]))
/* Fixed control and status samples. No data queues, DMA addresses, flash
 * contents, clock dates, sensor data, card IDs or serial numbers. */
bool survey_record(unsigned index) {
    static const u16 system[]={8,12,16,20,32,40,80,88,92,100,104,172,224};
    static const u16 pins[]={0,4,8,12,16};
    static const u16 mux[]={0x108,0x10c,0x114};
    static const u16 slot[]={0x14,0x18,0x1c};
    static const u16 panel[]={0,4,12,20};
    static const u16 flash[]={0,4,8,44};
    static const u16 adc[]={0,4,24};
    static const u16 usb[]={0,0x10,0x80,0x140,0x330,0x500,0x3b0,0x3b4,
                            0x20,0x24,0x3c0,0x34c,0x350,0x3bc,0x400,0x404};
    if(index>=SURVEY_ROWS || run.completed!=index) return false;
    u8 *p=run.rows[index];
    bytes(p,"HMO1",4);
    store32(p+4,index);
    bytes(p+8,assignment.e.key,32);
    store32(p+40,turn);
    store32(p+76,survey_time());
    TAKE(80,0xd0000000,system);
    u32 gates=read32(p+88), gates1=read32(p+92);
    if(gates!=0xffff || read32(p+100)!=0x8005 || read32(p+112)!=0x8c1d) return false;
    for(unsigned b=0;b<4;b++) TAKE(132+20*b,0xc0000000+32*b,pins);
    TAKE(212,0xc0000000,mux);
    TAKE(224,0xc0250000,slot);
    TAKE(236,0xc0090000,panel);
    TAKE(252,0xc0010000,flash);
    TAKE(268,0xc00d0000,adc);
    /* On the related part bit 2 of the second gate enables the USB
     * device. Never switch it on. Omit samples when it is absent. */
    if((gates1&4) && gates1<=65535 && gates1==reg(0xd0000014)) {
        TAKE(280,0xd1100000,usb);
        store32(p+344,1);
    }
    store32(p+348,reg(0xd0100038));
    store32(p+352,reg(0xff000000));
    store32(p+356,input());
    store32(p+360,survey_time());
    ++run.completed;
    return gp_watchdog_checkpoint();
}

static bool wait_for_supply(void) {
    /* Collect before and after the physical edge. A brief transition
     * does not authorize storage. A failed clock cannot extend the wait. */
    u32 start=survey_time(),last=start,service=start,flat=0,edge=0;
    for(;;) {
        u32 value=input(),t=survey_time();
        flat=t==last?flat+1:0;
        if(t-start>=30000000 || flat>4096 || t-last>100000 ||
           reg(0xc0020060)!=0xa061 || reg(0xd000005c)!=0x8c1d) return false;
        if(edge) {
            if(value!=0x24) return false;
            if(run.completed==8 && t-edge>=100000 && !survey_record(8)) return false;
            if(t-edge>=1000000) {
                if(!survey_record(9)) return false;
                connected=true;
                return true;
            }
        } else if(value==0x24) {
            if(!survey_record(7)) return false;
            edge=t;
        } else if(value!=0x20 && value!=0x21) return false;
        if(t-service>=100000) {
            if(!gp_watchdog_checkpoint()) return false;
            service=t;
        }
        last=t;
    }
}

__attribute__((noinline,noreturn)) void mini_stop(void) {
    for(;;) __asm__ volatile ("nop");
}
void boot_main(u32 clock,u32 mode) {
    Mini m={&run.banks,&assignment.e,incoming,__app_start,progress,clock,mode,0,6,false,NULL};
    const Binding *b=(const Binding *)BINDING_ADDR;
    if(assignment.identity!=0x314d4854 || assignment.action!=1 || turn<1 || turn>3 ||
       b->tag!=BINDING_ID || b->check!=fingerprint((const u8 *)b,offsetof(Binding,check)) ||
       !gp_entry_expected(clock,mode)) mini_stop();
    if(turn==1) {
        clear(&run,sizeof run);
        if(!mini_init(&m)) mini_stop();
    } else if(run.completed!=2*(turn-1) || run.check!=digest()) mini_stop();
    if(!early_model(clock,mode) || !gp_fine_begin(true) ||
       !survey_record(2*turn-2) || mini_run(&m,turn==1)!=FW_OK ||
       !survey_record(2*turn-1)) mini_stop();
    unsigned base=turn==1?0:turn==2?6:10;
    if(m.count!=(turn==1?6:4)) mini_stop();
    for(unsigned i=0;i<m.count;++i)
        for(unsigned j=0;j<MINI_RECORD;++j)
            run.rows[base+i][44+j]=m.report[i*MINI_RECORD+j];
    if(turn<3) {
        run.check=digest();
        if(next_start(&m,12+base+m.count)) {
            ++turn;
            __asm__ volatile("b reset" ::: "memory");
            __builtin_unreachable();
        }
    } else if(survey_record(6) && wait_for_supply() && survey_media(assignment.e.key,run.rows)) {
        (void)next_start(&m,12+SURVEY_ROWS);
    }
    mini_stop();
}
