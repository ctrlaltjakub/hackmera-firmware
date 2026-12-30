#include "gp_audio.h"
#include "microphone.h"
static Microphone microphone;
static int16_t corrected[MIC_OUTPUT];

static GpSound stream;
static bool lease=true;
static u32 moment;
static bool owns(void *user,bool recording) {
    (void)recording;
    return user==&stream && lease;
}
static u32 now(void *user) { (void)user;return moment; }
int exercise_arm(int command,u32 value) {
    int16_t *samples=(int16_t *)(uintptr_t)0x400000;
    switch(command) {
    case 'm':return microphone_feed(&microphone,samples,value,corrected);
    case 'f':return microphone_finish(&microphone,corrected);
    case 'p':return gp_sound_prepare(&stream,(GpSoundBoard){&stream,owns,now,value!=0});
    case 'r':return gp_sound_record(&stream,samples);
    case 'w':return gp_sound_play(&stream,samples);
    case 's':moment=value;return gp_sound_start(&stream);
    case 'i':moment=value;return gp_sound_interrupt(&stream);
    case 't':moment=value;return gp_sound_service(&stream);
    case 'x':return gp_sound_end(&stream);
    case 'l':lease=value;return lease;
    case '?':return stream.state;
    default:return -1;
    }
}
