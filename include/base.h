#ifndef HACKMERA_BASE_H
#define HACKMERA_BASE_H
#include "film.h"
#include <stdbool.h>
#include <stddef.h>

static inline u16 read16(const u8 *p) { return p[0] | p[1]<<8; }
static inline u32 read32(const u8 *p) { return read16(p) | (u32)read16(p+2)<<16; }
static inline void store16(u8 *p,u16 n) { p[0]=n; p[1]=n>>8; }
static inline void store32(u8 *p,u32 n) { store16(p,n); store16(p+2,n>>16); }
static inline void bytes(void *dest,const void *src,unsigned n) {
    u8 *d=dest;
    const u8 *s=src;
    while(n--) *d++=*s++;
}
static inline void clear(void *dest,unsigned n) {
    u8 *d=dest;
    while(n--) *d++=0;
}
static inline bool same(const void *a,const void *b,unsigned n) {
    const u8 *p=a,*q=b;
    while(n--) if(*p++!=*q++) return false;
    return true;
}
static inline u32 fingerprint(const u8 *p,unsigned n) {
    u32 a=2166136261u;
    while(n--) a=(a^*p++)*16777619u;
    return a;
}
static inline int wrap(int value,int step,int total) {
    return (value+total+step)%total;
}
static inline int limit(int x,int a,int b) { return x<a?a:x>b?b:x; }
static inline void number(char *out,unsigned width,u32 n) {
    while(width) { out[--width]='0'+n%10; n/=10; }
}
#endif
