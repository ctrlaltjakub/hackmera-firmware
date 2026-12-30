/* Whole cache lines in a dedicated device-owned window. */
#ifndef HM_GP_RANGE_H
#define HM_GP_RANGE_H
#include "base.h"
static volatile u32 *const cache=(volatile u32 *)(uintptr_t)0xff000000;
static inline bool gp_lines(u32 mode,bool prepare,u32 start,u32 size) {
    if((start|size)&31 || !size || start>=0x800000 || size>0x800000-start ||
       *cache!=mode || (mode!=0 && mode!=1 && mode!=3 && mode!=7)) return false;
    /* Range commands use byte counts. Finish any CPU writes before
     * invalidation. Do not write old lines back after the producer ran. */
    __asm__ volatile("":::"memory");
    if(prepare && (mode&4)) {
        cache[7]=size;
        cache[8]=start|0x80000002u;
    }
    if(prepare && (mode&3)==3) cache[4]=1;
    cache[7]=size;
    cache[8]=start|0x80000001u;
    if((mode&3)==3) cache[4]=1;
    __asm__ volatile("":::"memory");
    return *cache==mode;
}
#endif
