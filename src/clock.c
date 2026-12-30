#include "clock.h"

/* Local wall clock, without a timezone. The calendar supported by the
 * camera ends before the exceptional non-leap year 2100. */
static unsigned year_length(unsigned y) { return 365+!(y%4); }
static unsigned month_length(unsigned y,unsigned m) {
    static const u8 lengths[]={31,28,31,30,31,30,31,31,30,31,30,31};
    return lengths[m-1]+(m==2 && !(y%4));
}
bool calendar_encode(Clock t,unsigned base,u32 *seconds) {
    if(!clock_valid(t) || !seconds || base<2000 || t.year<base) return false;
    u32 days=t.day-1;
    for(unsigned y=base;y<t.year;y++) days+=year_length(y);
    for(unsigned m=1;m<t.month;m++) days+=month_length(t.year,m);
    *seconds=((days*24+t.hour)*60+t.minute)*60+t.second;
    return true;
}
bool calendar_decode(u32 seconds,unsigned base,Clock *t) {
    if(!t || base<2000 || base>2099) return false;
    u32 days=seconds/86400;
    unsigned y=base,m=1;
    while(y<2100 && days>=year_length(y)) days-=year_length(y++);
    if(y>=2100) return false;
    while(m<12 && days>=month_length(y,m)) days-=month_length(y,m++);
    *t=(Clock){y,m,days+1,seconds/3600%24,seconds/60%60,seconds%60};
    return true;
}
bool rtc_read(Rtc port,Clock *t) {
    u32 n;
    return port.sample && port.sample(port.user,&n) && calendar_decode(n,port.first_year,t);
}
bool rtc_update(Rtc port,Clock desired,Clock *actual) {
    u32 value,readback;
    if(!actual || !port.sample || !port.adjust || !calendar_encode(desired,port.first_year,&value)) return false;
    if(!port.adjust(port.user,value) || !port.sample(port.user,&readback) || readback-value>1) return false;
    return calendar_decode(readback,port.first_year,actual);
}
