#ifndef HM_BOOT_H
#define HM_BOOT_H
#include "release.h"

/* These capabilities only address the two application banks. Boot code,
 * settings, photo storage and the unit's recovery data are out of scope.
 * erase_bank must report failure unless the full bank was erased. */
typedef struct {
    void *user;
    bool (*read)(void *,unsigned bank,u32 offset,void *buffer,u32 size);
    bool (*erase_bank)(void *,unsigned bank);
    bool (*page)(void *,unsigned bank,u32 offset,const void *data,u32 size);
    bool (*power_ok)(void *);
} Banks;
typedef struct {
    Banks banks;
    Trust trust;
    bool (*accept)(void *,const Release *current,const Release *proposed);
    void *context;
} Loader;
typedef struct {
    unsigned bank;
    bool trial;
    Release release;
} Choice;
typedef struct {
    bool first_frame,display,storage,keys,usb,clock,watchdog;
} Startup;

/* A failed trial, missing power or incomplete write preserves a verified boot.
 * The only entry point is the fixed runtime start selected by board startup. */
Update boot_choose(Loader *l,bool allow_trial,Choice *chosen);
Update boot_load(Loader *l,const Choice *chosen,u8 *ram,unsigned usable);
Update boot_load_best(Loader *l,bool allow_trial,Choice *choice,u8 *ram,unsigned usable);
Update boot_stage(Loader *l,const Choice *running,const u8 *package,unsigned size);
Update boot_confirm(Loader *l,const Choice *running,Startup checks);
#endif
