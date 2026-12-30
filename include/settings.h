#ifndef HACKMERA_SETTINGS_H
#define HACKMERA_SETTINGS_H
#include "base.h"
enum { ORIGINALS=12, MAX_FILMS=16, CFG_V1=8864, CFG_V2=9504, SAVED_BYTES=40 };
enum { STAMP_OFF, STAMP_DATE, STAMP_TIME };
enum { ORDER_YMD, ORDER_DMY, ORDER_MDY };
enum { FLASH_AUTO, FLASH_ON, FLASH_OFF };
enum { SND_START, SND_STOP, SND_CAPTURE, SND_KEY, SND_ALERT };
typedef struct {
    u16 year;
    u8 month,day,hour,minute,second;
} Clock;
typedef struct {
    u32 id;
    char name[20];
    Look look;
    Extra extra;
    u16 icon[256];
} Film;
typedef struct {
    u16 filters;
    u8 start,flash,remember,raw,detail,sounds,photo_stamp,video_stamp,order;
} Preferences;
typedef struct {
    Preferences prefs;
    u32 active,config_id,generation;
    int count;
    u8 config_slot,revision;
    Film films[MAX_FILMS];
} Settings;
void settings_init(Settings *s);
bool settings_import(Settings *s,const u8 *data,u32 len);
bool settings_export(const Settings *s,u8 work[CFG_V2],u8 revision);
bool settings_restore(Settings *s,const u8 *data,u32 len);
void settings_save(const Settings *s,u8 data[SAVED_BYTES]);
int active_index(const Settings *s);
void step_film(Settings *s,int dir);
const char *film_name(const Settings *s);
bool clock_valid(Clock t);
void clock_edit(Clock *t,unsigned field,int dir,unsigned first_year);
unsigned stamp(char out[20],Clock t,int order,bool time);
#endif
