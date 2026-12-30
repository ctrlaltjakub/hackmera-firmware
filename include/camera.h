#ifndef HACKMERA_CAMERA_H
#define HACKMERA_CAMERA_H
#include "settings.h"

enum { LCD_W=160, LCD_H=80, VIEW_W=106, VIEW_LEFT=27 };
typedef enum {
    ASLEEP, SPLASH, MENU, PHOTO, VIDEO, RECORDING, PLAYBACK, MOVIE, PAUSED,
    OPTIONS, SET_CLOCK, SHORTCUT, DELETE_MENU, CONFIRM, USB_CARD, USB_WEBCAM,
    SAVING, FINISHING, SHUTDOWN, REVIEW_UPDATE, INSTALLING, RESTART_REQUIRED
} Mode;
typedef enum { POWER, SHUTTER, UP, DOWN, PLAY, KEYS } Button;
typedef enum {
    NO_WORK, TAKE_PHOTO, START_VIDEO, STOP_VIDEO, LOAD_FILE, PLAY_MOVIE,
    PAUSE_MOVIE, STOP_MOVIE, DELETE_ONE, DELETE_ALL, FORMAT, SAVE_CLOCK, END_SESSION, APPLY_UPDATE
} Action;
typedef enum {
    OK, BAD_SENSOR, NEED_CARD, LOW_BATTERY, NO_SPACE, READ_ERROR, WRITE_ERROR,
    NO_FILES, SAVED, FLASH_MESSAGE, NAME_MESSAGE, CLOCK_ERROR, CHECK_CARD, UPDATE_FAILED
} Notice;
typedef enum {
    PHOTO_STAMP, VIDEO_STAMP, DATE_ORDER, SET_DATE, START_MODE, IMAGE_FORMAT,
    PHOTO_DETAIL, FLASH_CHOICE, REMEMBER, START_SOUND, END_SOUND, SHUTTER_SOUND,
    KEY_SOUND, ALERT_SOUND, FORMAT_CARD, N_OPTIONS
} Option;
typedef struct {
    Action action;
    u32 serial;
    u32 item;
} Job;
typedef struct {
    Mode mode,from;
    Settings settings;
    Clock now,edit;
    u16 first_year;
    Job job;
    u32 epoch,entered,last_input,notice_until,record_at,media_count,current,seconds;
    int row,selection,field,choice,menu,battery,sound;
    bool card,sensor_ready,slow_media,video_file,dirty,attached,power_pending,playing,remote;
    u8 upgrade[3];
    Notice notice;
    Action destructive;
} Camera;
typedef struct {
    u32 changed,pressed;
    bool raw,stable,held;
    u8 origin;
} Key;
typedef struct {
    Key key[KEYS];
    bool suppress;
} Keys;
void camera_init(Camera *c);
void camera_on(Camera *c,u32 now);
void camera_key(Camera *c,Button key,bool held,u32 now);
void camera_buttons(Camera *c,Keys *keys,unsigned mask,u32 now);
void camera_tick(Camera *c,u32 now);
void camera_attached(Camera *c,bool attached,u32 now);
bool camera_finished(Camera *c,Job job,Notice result,u32 now);
void camera_offer(Camera *c,u8 major,u8 minor,u8 patch,u32 now);
void camera_movie_end(Camera *c,u32 now);
const char *option_value(const Camera *c,int row);
const char *option_label(int row);
void draw(const Camera *c,u16 *lcd,const u16 *view);
int sfx(int effect,u32 start,int16_t *out,int n);
#endif
