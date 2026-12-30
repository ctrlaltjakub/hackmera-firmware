/* Local test on an already operating, known legacy camera. No image
 * acquisition, SPI writes, sensor reset, configuration tables or blind bus scan.
 * The only bank change allowed on an SP device is the temporary ID page.
 * Restrict that to explicitly selected lab builds on an owner-verified unit. */
#include "identity_bus.h"
#ifdef COMBINED_CHECKS
void read_sensor(u8 *buffer) {
#else
void snapshot(u8 *buffer) {
#endif
#ifdef RESERVED_OUTPUTS
    if(!valid() || absent()) return;
#else
    static const char name[]="C:\\HMSENSE.ID";
    if(!valid() || absent() || exists(name)) return;
#endif
    int fd=open_sd("C:\\HMSENSE.REQ",0);
    if(fd<0) return;
    u8 extra;
    bool ok=read_sd(fd,buffer,64)==64 && read_sd(fd,&extra,1)==0;
    if(close_sd(fd)!=0 || !ok || !same(buffer,"HMSQ",4) ||
       buffer[4]!=1 || buffer[5]!=PROFILE || buffer[6] || buffer[7] ||
       fingerprint(buffer,60)!=read32(buffer+60) || absent()) return;
#ifdef COMBINED_CHECKS
    // The host reserves these bytes for the sensor and display result.
    for(unsigned i=8;i<24;i++) if(buffer[i]) return;
    bytes(buffer+256,buffer,64);
#endif
    u8 *context=buffer+128;
    Reading r;
    clear(&r,sizeof r);
    SensorKind kind=UNIDENTIFIED;
    if(bus_matches()) {
        bytes(context,(const u8*)CONTEXT,16);
        store32(context+12,128); /* bounded acknowledgement wait */
        SensorBus ops;
        ops.user=context;
        ops.get=read_address;
        ops.select_sp_page=NULL;
#if defined(OWNER_SP_BENCH) && PROFILE==8
        ops.select_sp_page=bank;
#endif
        kind=identify_one(&ops,ADDRESS,&r);
    }
    /* Leave bytes 24..59 untouched as a challenge from the requesting host. */
    bytes(buffer,"HMSI",4);
    buffer[6]=kind; buffer[7]=r.status;
    buffer[8]=r.address; buffer[9]=r.original_page; buffer[10]=r.last_page;
    for(int j=0;j<3;j++) store16(buffer+12+2*j,r.pairs[j]);
    store32(buffer+60,fingerprint(buffer,60));
#ifndef COMBINED_CHECKS
    if(absent() || exists(name)) return;
    fd=open_sd(name,0x602);
    if(fd<0) return;
    write_sd(fd,buffer,64);
    close_sd(fd);
    if(!absent()) flush_sd(2);
#endif
}
