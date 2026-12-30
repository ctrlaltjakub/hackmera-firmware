#ifndef HM_MINIMAL_H
#define HM_MINIMAL_H
#include "boot.h"
#include "gp_initial.h"

/* Standalone lab exercise. Exactly two known application bodies, no
 * hardware flash interface, no file or USB supplied addresses. */
enum { MINI_CODE=4096, MINI_BANK=1024+MINI_CODE, MINI_RECORD=32,
       MINI_A_BYTES=24, MINI_B_BYTES=32 };
typedef enum { ENTER=1, LOAD, SELECTED, RETURNED, UPDATING, STAGED, SKIPPED } Step;
enum { PROGRESS=255, NO_BANK=255 };
typedef struct {
    u8 key[32],first[FW_HEADER],second[FW_HEADER];
} Examples;
typedef struct { u8 bytes[2][MINI_BANK]; } MiniStore;
typedef struct Mini Mini;
typedef struct {
    bool (*save)(const Mini *,Step,unsigned status,const Choice *choice);
    bool (*package)(u8 *dst);
} MiniMedia;
struct Mini {
    MiniStore *store;
    const Examples *examples;
    u8 *work; /* FW_HEADER+MINI_CODE bytes */
    u8 *output; /* MINI_CODE bytes at a fixed address */
    volatile u8 *report;
    u32 clock,watchdog;
    unsigned count,limit;
    bool warm;
    const MiniMedia *media;
};
u32 hma(u32,u32) __attribute__((visibility("hidden")));
u32 hmb(u32,u32) __attribute__((visibility("hidden")));
bool mini_note(Mini *,Step,unsigned status,const Choice *choice,u32 returned);
bool mini_init(Mini *);
Update mini_run(Mini *,bool request);
#endif
