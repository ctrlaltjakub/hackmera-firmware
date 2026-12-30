/* Independent reset and SD path on an emulator. This test assumes card
 * power, channel zero pin routing, a running oscillator and known presence.
 * There is no boot header, internal flash writer or real provisioning. */
#include "minimal.h"
#include "startup.h"
#include "gp_sd.h"
#include "gp_tick.h"
#include "gp_watchdog.h"
#include "ff.h"
#ifdef MINI_CHAIN_TEST
#include "diskio.h"
#include "binding.h"
#endif
#ifdef MINI_EARLY_TEST
#include "early.h"
#endif
#ifdef MINI_USB_TEST
#include "restart.h"
#endif

enum { SECTOR=512, SLOT_COUNT=64, BANK=1, LOG=12, MAX_NOTES=6 };
static const char file[]="HMBOOT.ID";
#ifdef MINI_SURVEY_TEST
#include "survey.h"
#else
extern u8 __app_start[];
typedef struct {
    u32 identity,action;
    Examples e;
} Assignment;
Assignment assignment={.identity=0xffffffffu};
static MiniStore store;
static u8 incoming[FW_HEADER+MINI_CODE];
static unsigned tail;
volatile u8 progress[MAX_NOTES*MINI_RECORD];
volatile u32 result;
volatile Interrupt irq_target;
#endif
static u8 scratch[SECTOR];
static Volume volume;

static u32 running_clock;
/* No mechanical detect input has been identified. Under the slot power
 * assumption this check only vetoes access if timing is lost. An absent
 * card must still fail negotiation before storage can be used. */
static bool slot_available(void *ctx) {
    (void)ctx;
#ifdef MINI_SURVEY_TEST
    if(!survey_connected() || *(volatile const u32 *)0xd0000068!=0x24) return false;
#elif defined(MINI_BATTERY_TEST)
    if((*(volatile const u32 *)0xd0000068&~1u)!=0x20) return false;
#endif
    uint64_t sample=gp_entry_sample();
    return (u32)sample==running_clock && gp_entry_expected(sample,sample>>32) &&
           *(volatile const u32 *)0xc0020060==0xa061;
}
/* Use only elapsed intervals inside a polling deadline. No pending SD
 * transaction spans signature verification or application execution. */
static u32 elapsed(void *ctx) {
    (void)ctx;
    static u32 us,fraction;
    static u16 last;
    u16 now=*(volatile const u32 *)0xc0020070;
    u32 n=(u16)(now-last)*16u+fraction;
    last=now; fraction=n%9;
    us+=n/9;
    return us;
}
static GpSlot slot={NULL,elapsed,slot_available,144000000,0};
static SdCard card;

/* A large mirrored FAT volume may need many thousands of sector reads
 * before the first log record. Report progress only on successful data,
 * never while waiting for the controller or retrying a failed transfer. */
static Blocks card_io;
static unsigned completed;
#ifdef MINI_MEASURE_TEST
#ifndef MINI_BATTERY_TEST
#error "Timing measurements require the isolated battery stage"
#endif
/* Local observations only. No extra commands, sectors or write permits.
 * The count excludes the boot-sector identity read outside read_progress.
 * The 16-bit clock can miss wraps outside the polled card transactions. */
static u32 initial_power,read_count,mount_begin,mount_end;
static u32 battery_input(void) {
    return *(volatile const u32 *)0xd0000068;
}
static bool timed_mount(void) {
    mount_begin=elapsed(NULL);
    if(!storage_mount(&volume)) return false;
    mount_end=elapsed(NULL);
    return true;
}
static void timing(u8 *p) {
    bytes(p,"HMT2",4);
    store32(p+4,initial_power);
    store32(p+8,battery_input());
    store32(p+12,read_count);
    store32(p+16,mount_begin);
    store32(p+20,mount_end);
    store32(p+24,elapsed(NULL));
}
#endif
#ifdef MINI_CHAIN_TEST
/* Only for the already allocated one-cluster lab journal. The loader
 * observed the same allocation twice. No directory, free-space hint,
 * allocation map or other file is a permitted destination. */
static const Binding *const binding=(const Binding *)BINDING_ADDR;
static u32 scratch_at,permit;
static const u8 *frame;
static bool bound(void) {
    return binding->tag==BINDING_ID && binding->serial &&
           binding->check==fingerprint((const u8 *)binding,offsetof(Binding,check)) &&
           same(binding->card,card.id,sizeof card.id) &&
           card.sectors==TEST_SECTORS && card.block_address &&
           binding->log>DATA_BLOCK && binding->log<=TEST_SECTORS-SLOT_COUNT &&
           (binding->log-DATA_BLOCK)%SLOT_COUNT==0;
}
static bool same_volume(void) {
    if(bound() && card_io.read && card_io.read(card_io.user,FIRST_BLOCK,scratch,1) &&
       read32(scratch+67)==binding->serial && !scratch[65]) return true;
    /* The card was selected but nothing has been mounted or written.
     * Release only an idle controller still owned by this session. */
    storage_lost(&volume);
    if(card_io.sync && card_io.sync(card_io.user)) (void)gp_sd_end(&slot,&card);
    return false;
}
static bool write_journal(void *user,u32 first,const void *src,u32 count) {
    if(!permit || first!=permit || count!=1 || !frame || src!=frame ||
       user!=card_io.user || !bound() || first<=binding->log ||
       first-binding->log>=SLOT_COUNT || first==binding->log+11) return false;
    permit=0;
    frame=NULL;
    return card_io.write(user,first,src,count);
}
#endif
static bool read_progress(void *user,u32 first,void *dst,u32 count) {
    if(!dst || !count || first>=card_io.count || count>card_io.count-first ||
       count>0x7fffffu || user!=card_io.user) return false;
#ifdef MINI_CHAIN_TEST
    if(dst==scratch) scratch_at=count==1?first:0;
#endif
    u8 *p=dst;
    while(count) {
        unsigned n=64-completed;
        if(n>count) n=count;
        if(!card_io.read(user,first,p,n)) return false;
#ifdef MINI_MEASURE_TEST
        read_count+=n;
#endif
        completed+=n;
        if(completed==64) {
            completed=0;
            if(!gp_watchdog_checkpoint()) return false;
        }
        count-=n;
        first+=n;
        p+=n*SECTOR;
    }
    return true;
}
static Blocks checked_media(void) {
    card_io=sd_device(&card);
    Blocks result=card_io;
    if(result.read) result.read=read_progress;
#ifdef MINI_CHAIN_TEST
    if(result.write) result.write=write_journal;
#endif
    return result;
}

static bool read_file(const char *path,unsigned size,unsigned at,void *dst,unsigned n) {
    FIL f;
    UINT got=0;
    if(!storage_local(&volume) || f_open(&f,path,FA_READ)!=FR_OK) return false;
    bool ok=f_size(&f)==size && at<=size && n<=size-at && f_lseek(&f,at)==FR_OK &&
        f_read(&f,dst,n,&got)==FR_OK && got==n;
    return f_close(&f)==FR_OK && ok;
}
static bool read_slots(unsigned pos,u8 *dst,unsigned count) {
#ifdef MINI_CHAIN_TEST
    scratch_at=0;
#endif
    return pos<SLOT_COUNT && count && count<=SLOT_COUNT-pos &&
           read_file(file,SLOT_COUNT*SECTOR,pos*SECTOR,dst,count*SECTOR);
}
static bool save_slot(unsigned pos,const u8 *src) {
#ifdef MINI_CHAIN_TEST
    /* Reopen through FatFs in read mode to resolve this exact sector.
     * A direct read of one aligned sector must reach the block driver.
     * Failure to observe that transfer means no write can be approved.
     * Retain the normal storage ownership, flush and readback checks. */
    if(!pos || pos>=SLOT_COUNT || pos==11 || !src || src==scratch ||
       !storage_writable(&volume) || volume.needs_check || !bound() ||
       !read_slots(pos,scratch,1) || scratch_at!=binding->log+pos) return false;
    permit=scratch_at;
    frame=src;
    bool ok=disk_write(0,src,permit,1)==RES_OK && !permit && !frame;
    permit=0;
    frame=NULL;
    return ok && storage_flush(&volume) && read_slots(pos,scratch,1) &&
           scratch_at==binding->log+pos && same(src,scratch,SECTOR);
#else
    /* Only the supplied test file may be changed. Do not create, truncate,
     * grow, format or silently recover any file. Close, sync and reopen. */
    FIL f;
    UINT wrote=0;
    if(!pos || pos>=SLOT_COUNT || !storage_writable(&volume) ||
       f_open(&f,file,FA_WRITE|FA_OPEN_EXISTING)!=FR_OK) return false;
    bool ok=f_size(&f)==SLOT_COUNT*SECTOR && f_lseek(&f,pos*SECTOR)==FR_OK &&
        f_write(&f,src,SECTOR,&wrote)==FR_OK && wrote==SECTOR && f_sync(&f)==FR_OK;
    return f_close(&f)==FR_OK && ok && storage_flush(&volume) &&
        read_slots(pos,scratch,1) && same(src,scratch,SECTOR);
#endif
}
#ifdef MINI_SURVEY_TEST
u32 survey_time(void) { return elapsed(NULL); }
bool survey_media(const u8 *key,Observation rows[SURVEY_ROWS]) {
    /* The three application runs are over. Do one full map comparison
     * before writing only to blank slots of this exact one-use journal. */
    running_clock=0x8c1d;
    if(!survey_connected() || !survey_record(10) ||
       !sd_start(&card,gp_sd(&slot,4,12000000)) ||
       !storage_begin(&volume,checked_media(),(Clock){0}) ||
       !same_volume() || !survey_record(11) || !storage_mount(&volume) ||
       !storage_writable(&volume) || volume.needs_check || !survey_record(12) ||
       !read_slots(0,scratch,1) || scratch_at!=binding->log ||
       !same(scratch,"HMD1",4) || !same(scratch+4,key,32) ||
       fingerprint(scratch,508)!=read32(scratch+508)) return false;
    for(unsigned n=1;n<SLOT_COUNT;n++) {
        if(!read_slots(n,scratch,1) || scratch_at!=binding->log+n) return false;
        u8 fill=n<=10?255:0;
        for(unsigned j=0;j<SECTOR;j++) if(scratch[j]!=fill) return false;
    }
    if(!survey_record(13)) return false;
    for(unsigned i=0;i<SURVEY_ROWS;i++) {
        u8 *p=rows[i];
        if(!same(p,"HMO1",4) || read32(p+4)!=i || !same(p+8,key,32) ||
           !same(p+44,"HMB1",4) || fingerprint(p+44,28)!=read32(p+72)) return false;
        store32(p+508,fingerprint(p,508));
        if(!save_slot(LOG+i,p) || !gp_watchdog_checkpoint()) return false;
    }
    return storage_end(&volume) && gp_sd_end(&slot,&card);
}
#else
static bool save_bank(const u8 *bank) {
    /* Invalidate the old header before replacing any payload. A complete
     * candidate becomes discoverable only with the final header write. */
    u8 erased[SECTOR];
    for(unsigned i=0;i<SECTOR;i++) erased[i]=255;
    if(!save_slot(BANK,erased)) return false;
    for(unsigned i=1;i<MINI_BANK/SECTOR;i++)
        if(!save_slot(BANK+i,bank+i*SECTOR)) return false;
    return save_slot(BANK,bank);
}
static bool empty(const u8 *p) {
    for(unsigned i=0;i<SECTOR;i++) if(p[i]) return false;
    return true;
}
static bool save(const Mini *m,Step step,unsigned status,const Choice *choice) {
    const u8 *bank=m->store->bytes[1];
    if(step==STAGED && status==FW_OK && !save_bank(bank)) return false;
    if(step==SELECTED && choice && choice->trial &&
       !save_slot(BANK+1,bank+SECTOR)) return false;
    /* Publish a complete prefix per sector. Keep the previous prefix
     * intact if this one tears. No writes or dispatch after a bad read. */
    if(tail>=SLOT_COUNT || !read_slots(tail,scratch,1) || !empty(scratch)) return false;
    u8 frame[SECTOR]={0};
    bytes(frame,"HMR1",4);
    store32(frame+4,tail);
    bytes(frame+8,m->examples->key,32);
    store32(frame+40,m->count);
    for(unsigned i=0;i<m->count*MINI_RECORD;i++) frame[44+i]=m->report[i];
#ifdef MINI_MEASURE_TEST
    _Static_assert(44+MAX_NOTES*MINI_RECORD<=480,"Timing overlaps checkpoints");
    timing(frame+480);
#endif
    store32(frame+508,fingerprint(frame,508));
    if(!save_slot(tail,frame)) return false;
    tail++;
    return gp_watchdog_checkpoint();
}
static bool package(u8 *p) {
    return read_file("HMTEST.HMX",FW_HEADER+MINI_CODE,0,p,FW_HEADER+MINI_CODE);
}
static const MiniMedia journal={save,package};

/* A trial requires a complete staging report as the most recent record.
 * This is a second guard against a lost attempt sector. The signed payload
 * and its fixed test body still go through their own verification. */
static bool staged(const Mini *m) {
    static const u8 steps[]={ENTER,LOAD,SELECTED,RETURNED,UPDATING,STAGED};
    _Static_assert(sizeof steps==MAX_NOTES,"stage record count");
    if(tail!=LOG+MAX_NOTES || !same(scratch,"HMR1",4) ||
       read32(scratch+4)!=tail-1 || !same(scratch+8,m->examples->key,32) ||
       read32(scratch+40)!=MAX_NOTES || fingerprint(scratch,508)!=read32(scratch+508)) return false;
    for(unsigned i=0;i<MAX_NOTES;i++) {
        const u8 *r=scratch+44+i*MINI_RECORD;
        unsigned expected=(steps[i]==LOAD || steps[i]==UPDATING)?PROGRESS:FW_OK;
        if(!same(r,"HMB1",4) || r[4]!=steps[i] || r[5]!=expected || r[7] ||
           read32(r+24)!=i+1 || fingerprint(r,28)!=read32(r+28)) return false;
    }
    return true;
}
static bool erased(const u8 *p,unsigned size) {
    for(unsigned i=0;i<size;i++) if(p[i]!=255) return false;
    return true;
}
static bool open_card(Mini *m,bool *request) {
#ifdef MINI_EARLY_TEST
    running_clock=early_running_clock(m->clock);
#else
    running_clock=m->clock;
#endif
#ifdef MINI_MEASURE_TEST
    initial_power=battery_input();
#endif
    if(!gp_fine_begin(true) || !gp_watchdog_checkpoint() ||
       !sd_start(&card,gp_sd(&slot,4,12000000)) ||
       !storage_begin(&volume,checked_media(),(Clock){0}) ||
#ifdef MINI_CHAIN_TEST
       !same_volume() ||
#endif
#ifdef MINI_MEASURE_TEST
       !timed_mount() ||
#else
       !storage_mount(&volume) ||
#endif
       !storage_writable(&volume) ||
       !read_slots(0,scratch,1) || !same(scratch,"HMD1",4) ||
       !same(scratch+4,m->examples->key,32) ||
#ifdef MINI_CHAIN_TEST
       volume.needs_check || scratch_at!=binding->log ||
#endif
       fingerprint(scratch,508)!=read32(scratch+508)) return false;
    /* Scan back to the last occupied sector, including any torn record.
     * Reserve enough space for every checkpoint before considering a trial. */
    for(tail=SLOT_COUNT;tail>LOG;--tail) {
        if(!read_slots(tail-1,scratch,1)) return false;
        if(!empty(scratch)) break;
    }
    /* A fixed test assignment can survive another boot. Consume it once
     * per fresh session. Even a torn entry prevents a second staging. */
    bool trial=staged(m);
    u8 *bank=m->store->bytes[1];
    if(tail>SLOT_COUNT-MAX_NOTES || !gp_watchdog_checkpoint() ||
       !read_slots(BANK,bank,MINI_BANK/SECTOR)) return false;
    *request=assignment.action==1 && tail==LOG && erased(bank,MINI_BANK);
    /* There is no confirmation path in this test. Never import an
     * already attempted or purportedly confirmed program from the card. */
    if((!trial || !erased(bank+SECTOR,SECTOR)) && !mini_init(m)) return false;
    m->media=&journal;
    return true;
}
#ifdef MINI_BATTERY_TEST
extern bool next_start(const Mini *m,unsigned tail);
extern void declined_volume(bool readonly,bool needs_check);
#endif
__attribute__((noinline,noreturn)) void mini_stop(void) {
    for(;;) __asm__ volatile ("nop");
}
void boot_main(u32 clock,u32 watchdog) {
    Mini m={&store,&assignment.e,incoming,__app_start,progress,clock,watchdog,0,MAX_NOTES,false,NULL};
    result=FW_UNKNOWN;
    if(assignment.identity!=0x314d4854 || assignment.action>1 ||
       !gp_entry_expected(clock,watchdog) || !mini_init(&m)) {
        mini_note(&m,ENTER,FW_UNKNOWN,NULL,0);
        mini_stop();
    }
#ifdef MINI_EARLY_TEST
    if(!early_model(clock,watchdog)) {
        mini_note(&m,ENTER,FW_UNKNOWN,NULL,0);
        mini_stop();
    }
#endif
    bool request=false;
    if(!open_card(&m,&request)) {
#ifdef MINI_BATTERY_TEST
        /* An unrelated stale entry in the second allocation map can
         * survive a normal camera boot. Preserve both maps and refuse
         * the trial. A failed transfer still requires a cold restart. */
        if(storage_local(&volume) && (volume.readonly || volume.needs_check)) {
            if(!m.media && !volume.changed && !volume.mark_owned &&
               !volume.open_files && !volume.unsafe && !volume.writing &&
               !permit && !frame && storage_end(&volume) && gp_sd_end(&slot,&card))
                declined_volume(volume.readonly,volume.needs_check);
            mini_stop();
        }
#endif
        /* Do not inspect a partially read bank. The factory test copy is
         * available even with no working SD transport or journal space. */
        if(!mini_init(&m)) mini_stop();
        result=mini_run(&m,false);
        if(result==FW_OK && assignment.action) {
            mini_note(&m,SKIPPED,FW_STORAGE,NULL,0);
            result=FW_STORAGE;
        }
    } else result=mini_run(&m,request);
#if defined(MINI_USB_TEST) || defined(MINI_BATTERY_TEST)
    /* No command processing while the card is open. An unsafe start may
     * only supply a diagnostic report. The host cannot select an address. */
    bool clean=m.media==&journal && result==FW_OK && storage_end(&volume) &&
               gp_sd_end(&slot,&card) && tail<=SLOT_COUNT-MAX_NOTES;
#ifdef MINI_CHAIN_TEST
    if(!clean) mini_stop();
#endif
#ifdef MINI_BATTERY_TEST
    if(clean && next_start(&m,tail)) {
#else
    if(mini_link(&m,result,tail,clean,elapsed)) {
#endif
        __asm__ volatile ("b reset" ::: "memory");
        __builtin_unreachable();
    }
#endif
    mini_stop();
}
#endif
