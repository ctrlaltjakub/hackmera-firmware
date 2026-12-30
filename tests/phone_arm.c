#include "settings.h"
static Settings s;
u32 exercise_arm(const u8 *before,const u8 *after,u32 n) {
    settings_init(&s);
    if(!settings_import(&s,before,CFG_V2) || s.count!=2) return 1;
    u32 a=s.films[0].id,b=s.films[1].id;
    u32 art=fingerprint((u8 *)s.films[0].icon,512);
    if(!settings_import(&s,after,n) || s.count!=2 || s.films[0].id!=b || s.films[1].id!=a) return 2;
    if(fingerprint((u8 *)s.films[1].icon,512)!=art) return 3;
    if(s.prefs.photo_stamp!=STAMP_TIME || s.prefs.order!=ORDER_MDY || s.prefs.start!=2 ||
        !s.prefs.video_stamp || s.prefs.sounds!=19 || s.revision!=1) return 4;
    return s.config_id;
}
