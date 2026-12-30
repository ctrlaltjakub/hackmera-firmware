#ifndef HM_RUNTIME_H
#define HM_RUNTIME_H
#include "usb.h"
#include "boot.h"
#include "library.h"
#include "playback.h"
#include "internal.h"
#include "sensor.h"
#include "meter.h"
#include "microphone.h"
#include "enlarge.h"

enum { IMAGE_SPACE=1024*1024, FRAME_SPACE=960*720*3/2 };
typedef struct {
    void *user;
    Rtc rtc;
    Internal pocket;
    UsbIdentity drive,webcam,remote;
    UsbInfo info;
    Loader *loader;
    const Choice *running;
    SensorBus sensor;
    /* Sensor start must include a real first-frame test. A matching address
     * is insufficient. The flash belongs to exactly one physical exposure. */
    bool (*start)(void *,SensorKind);
    /* Return a complete packed exposure or NULL. Either fill fallback,
     * or lend an independent sensor bank until the next exposure. */
    const u8 *(*expose)(void *,bool flash,u8 fallback[SENSOR_BYTES]);
    /* Only used with a separate stable sensor bank. No engine may own
     * the frame after return. Unsupported sources use the CPU encoder. */
    bool (*still)(void *,VideoFrame *,Packet *);
    bool (*video)(void *,bool start);
    MicrophoneRate microphone;
    void (*display)(void *,const u16 *pixels);
    void (*power_down)(void *);
    bool (*usb)(void *,Usb *endpoint); /* NULL withdraws the USB interface. */
    u32 (*milliseconds)(void *);
} Board;

typedef struct {
    Camera camera;
    Keys keys;
    Board board;
    Volume media;
    Library catalog;
    Pocket pocket;
    Usb usb;
    Remote remote;
    u32 remote_session;
    Recorder recorder;
    Source source;
    Timeline timeline;
    Decoder decoder;
    union { Scratch scratch; Enlargement enlargement; };
    Meter meter;
    Microphone audio;
    Sampling sampling;
    bool have_frame;
    u32 serial,spare;
    Reading sensors[2];
    SensorKind kind;
    u32 last_clock,stamp,played_at,elapsed,paint,encoded;
    int effect;
    u32 cursor,sound_pos,package_size;
    bool slot,view_ok,high_speed,dim,failed,published,report_bad_settings;
    u16 lcd[LCD_W*LCD_H],view[VIEW_W*LCD_H];
    u8 settings[CFG_V2];
    union {
        struct { u8 raw[SENSOR_BYTES],gp[FRAME_SPACE],jpeg[IMAGE_SPACE]; };
        VideoFrame video_frame;
    };
} Runtime;

bool remote_requested(const Runtime *r);
bool remote_open(Runtime *r,u32 ms);
bool remote_step(Runtime *r,u32 ms,bool physical);
bool runtime_start(Runtime *r,Board b,Blocks *card,int battery);
bool runtime_insert(Runtime *r,Blocks card);
void runtime_remove(Runtime *r);
void runtime_attach(Runtime *r,bool connected,bool high_speed);
void runtime_step(Runtime *r,unsigned keys,int battery);
typedef struct {
    const u8 *data; /* completed packed BGGR10 buffer, distinct from gp */
    u32 bytes,serial;
    SensorTiming timing;
    Integration actual;
    bool settled;
} LiveFrame;
bool runtime_raw(Runtime *r,LiveFrame frame,ReadingPlan *out);
bool runtime_preview(Runtime *r,u8 gp[PREVIEW_SIZE],bool dark);
bool runtime_video(Runtime *r,u8 *gp,int w,int h);
bool runtime_packet(Runtime *r,const u8 *jpeg,u32 bytes);
/* Reserve a frame only during video or on a negotiated webcam stream.
 * The consumer retains it until the last USB packet has left. */
VideoFrame *runtime_video_buffer(Runtime *r,FrameMode mode);
bool runtime_submit(Runtime *r,FrameMode mode,
    bool (*encode)(void *,VideoFrame *,FrameMode,Packet *),void *user);
bool runtime_audio_in(Runtime *r,const int16_t *samples,u32 count);
unsigned runtime_audio_out(Runtime *r,int16_t *pcm,unsigned capacity);
#endif
