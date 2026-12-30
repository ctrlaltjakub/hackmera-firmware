/* Read-only internal memory backup for an ALREADY installed legacy Hackmera
 * loader. All output goes to new files on the SD card. This is a snapshot of
 * what runs now. The original factory image cannot be recovered retroactively.
 *
 * The addresses are the local file + flash-read ABI of two legacy releases.
 * See docs/RESEARCH.md. Fingerprints check build compatibility, not authenticity.
 * No SPI write or erase entry point is present. */
#include "base.h"
enum { CHIP=2097152, BLOCK=8192, REQUEST=64, PAGE=256 };
#include "legacy.h"
#ifdef COMBINED_CHECKS
bool service_ready(void);
#else
static bool service_ready(void) {return !absent();}
#endif
static bool request_ok(u8 *r) {
    int fd=open_sd("C:\\HMSNAP.REQ",0);
    if(fd<0) return false;
    u8 extra;
    bool ok=read_sd(fd,r,REQUEST)==REQUEST && read_sd(fd,&extra,1)==0;
    return close_sd(fd)==0 && ok && same(r,"HMCP",4) && r[4]==1 && r[5]==PROFILE && r[6]==1 && !r[7] && !read32(r+12) &&
        read32(r+8)==CHIP && read32(r+60)==fingerprint(r,60);
}
/* Two complete passes, interleaved with SD reads only during the second.
 * Compare every byte, including settings and internal photo storage. */
static bool pass(int fd,u8 *work,bool verify,u32 *hash) {
    u8 *other=work+BLOCK;
    u32 value=2166136261u;
    for(u32 pos=0;pos<CHIP;pos+=BLOCK) {
        if(!service_ready()) return false;
        for(u32 i=0;i<BLOCK;i+=PAGE)
            if(read_page(pos+i,work+i)<0) return false;
        if(!pos && !same(work,"SPII",4)) return false;
        if(verify) {
            if(read_sd(fd,other,BLOCK)!=BLOCK || !same(work,other,BLOCK)) return false;
            for(u32 i=0;i<BLOCK;i++) value=(value^work[i])*16777619u;
        } else if(write_sd(fd,work,BLOCK)!=BLOCK) return false;
        if((pos&65535)==0) yield_tick(1);
    }
    *hash=value;
    return !verify || read_sd(fd,other,1)==0;
}
#ifdef COMBINED_CHECKS
void read_installed(u8 *buffer) {
#else
void snapshot(u8 *buffer) {
#endif
    static const char data[]="C:\\HMCOPY.HMB";
    static const char receipt[]="C:\\HMCOPY.OK";
    u8 *request=buffer+2*BLOCK;
#ifdef RESERVED_OUTPUTS
    if(!valid() || !service_ready() || !request_ok(request) ||
       !reserved(receipt,request,buffer,REQUEST) || !reserved(data,request,buffer,CHIP)) return;
    u32 hash;
#else
    if(!valid() || !service_ready() || !request_ok(request) || exists(data) || exists(receipt)) return;
    /* The legacy service rejects 0x202. The known create mode 0x602 also
     * truncates, so reserve the two unused names on the host and check
     * again immediately before opening either on the single-owner card. */
    u32 hash;
    if(!service_ready() || exists(data)) return;
#endif
    int fd=open_sd(data,RESULT_MODE);
    if(fd<0) return;
    bool ok=pass(fd,buffer,false,&hash);
    if(close_sd(fd)!=0 || absent()) return;
    flush_sd(2);
    if(!ok || !service_ready()) return;
    fd=open_sd(data,0);
    if(fd<0) return;
    ok=pass(fd,buffer,true,&hash);
    if(close_sd(fd)!=0 || !ok || !service_ready()) return;
#ifdef RESERVED_OUTPUTS
    if(!reserved(receipt,request,buffer,REQUEST)) return;
#else
    if(exists(receipt)) return;
#endif
    store32(request+12,hash);
    request[7]=2;
    store32(request+60,fingerprint(request,60));
    fd=open_sd(receipt,RESULT_MODE);
    if(fd<0) return;
    write_sd(fd,request,REQUEST);
    close_sd(fd);
    if(!absent()) flush_sd(2);
}
