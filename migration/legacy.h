/* Authorised interoperability with the SD services on the two legacy loaders.
 * Only for migration tools. Excluded from the standalone firmware. */
#ifndef LEGACY_H
#define LEGACY_H
#include "base.h"
#if PROFILE==8
#define API(n) (n)
#define VERSION 0xde760
#define BUILD 0xda8e5
#define EXPECT(early,late) (early)
#elif PROFILE==12
#define API(n) ((n)+0x428)
#define VERSION 0xdeb88
#define BUILD 0xdad0d
#define EXPECT(early,late) (late)
#else
#error Unknown legacy profile
#endif
#define open_sd ((int (*)(const char *,int))API(0xe2e48))
#define close_sd ((int (*)(int))API(0xe28e0))
#define read_sd ((int (*)(int,void *,int))API(0xe2ea8))
#define write_sd ((int (*)(int,const void *,int))API(0xe3130))
#define yield_tick ((void (*)(int))API(0x90170))
#define flush_sd ((void (*)(int))API(0xe23cc))
#define read_page ((int (*)(u32,void *))0x119c)
static bool valid(void) {
    return *(const volatile u32 *)VERSION==BUILD &&
        fingerprint((const u8 *)0x119c,48)==0x13d11b1d &&
        fingerprint((const u8 *)API(0xe2e48),48)==0x9a255fed &&
        fingerprint((const u8 *)API(0xe28e0),48)==EXPECT(0xd890e10d,0x3ced010b) &&
        fingerprint((const u8 *)API(0xe2ea8),48)==EXPECT(0x9b443177,0xad158f05) &&
        fingerprint((const u8 *)API(0xe3130),48)==EXPECT(0x9f0d3b44,0x81522b6e) &&
        fingerprint((const u8 *)API(0x90170),48)==EXPECT(0x026ca413,0xf5b68866) &&
        fingerprint((const u8 *)API(0xe23cc),48)==EXPECT(0x3f853930,0xb253b69e);
}
/* This runs INSIDE the mount task. The UI can still claim the card is
 * missing for the entire call. Use the mount task's drive number together
 * with the filesystem's independent drive record. Check at every block. */
static bool absent(void) {
    enum {
        drive_byte=EXPECT(0x10b4e7,0x10b1e7), slot=EXPECT(0x1a8bdc,0x1a88dc),
        volume=EXPECT(0x1a89fc,0x1a86fc), table=EXPECT(0xe5c78,0xe60b8)
    };
    return *(const volatile u32 *)0x31ac!=drive_byte ||
        *(const volatile u8 *)drive_byte!=2 ||
        *(const volatile u32 *)table!=slot ||
        *(const volatile u32 *)(slot+2*0x110+0x108)!=volume ||
        *(const volatile u8 *)volume!=2;
}
#ifdef RESERVED_OUTPUTS
#if PROFILE!=8 || !defined(COMBINED_CHECKS)
#error Only the verified combined v008 helper can fill reserved files
#endif
/* Android creates the complete file first. The camera must never create,
 * truncate, grow, or repurpose an existing file in this mode. */
#define RESULT_MODE 2
bool service_ready(void);
static inline bool reserved(const char *name,const u8 *request,u8 *work,u32 total) {
    if(!service_ready()) return false;
    int fd=open_sd(name,0);
    if(fd<0) return false;
    bool ok=true;
    for(u32 pos=0;ok && pos<total;) {
        unsigned n=total-pos>8192?8192:total-pos;
        if(!service_ready() || read_sd(fd,work,n)!=(int)n) {ok=false;break;}
        for(unsigned i=0;i<n;i+=64)
            if(!same(work+i,request,64)) {ok=false;break;}
        pos+=n;
        if(!(pos&65535)) yield_tick(1);
    }
    if(ok) ok=read_sd(fd,work,1)==0;
    return close_sd(fd)==0 && ok && service_ready();
}
#else
#define RESULT_MODE 0x602
#endif
static inline bool exists(const char *name) {
    int fd=open_sd(name,0);
    if(fd<0) return false;
    close_sd(fd);
    return true;
}
#endif
