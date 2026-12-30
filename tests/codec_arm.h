/* Link the actual video and webcam consumers. Only the test harness can
 * manipulate artificial cable events and retrieve their transport packets. */
#include "gp_jpeg.h"
#include "gp_audio.h"
static GpSound sound;
static bool audio_lease(void *ctx,bool recording) {
    return ctx==&unit && (recording?unit.camera.mode==RECORDING:
        (unit.camera.mode==MOVIE || unit.camera.mode==PLAYBACK));
}
static bool play_chunk(void) {
    int16_t block[SOUND_SAMPLES]={0};
    runtime_audio_out(&unit,block,SOUND_SAMPLES);
    return gp_sound_play(&sound,block);
}
static u32 elapsed_job;
static bool lease;
static u32 time_for_jpeg(void *ctx) { (void)ctx; return elapsed_job++; }
static bool owns_codec(void *ctx,const VideoFrame *f) {
    return ctx==&unit && lease && f==&unit.video_frame;
}
static GpJpeg codec={&unit,time_for_jpeg,owns_codec,false};
static bool encode_packet(void *ctx,VideoFrame *f,FrameMode mode,Packet *packet) {
    return gp_encode(ctx,f,mode,packet);
}
/* This is a fixed bank in the emulated board only. No USB input chooses
 * a memory address. Count exposures separately from codec invocations. */
static u32 captures;
static const u8 *pinned_exposure(void *ctx,bool fire,u8 *fallback) {
    (void)ctx;(void)fire;(void)fallback;
    u8 *raw=(u8 *)(uintptr_t)0x600000;
    ++captures;
    sunset(raw);
    return raw;
}
static bool encode_photo(void *ctx,VideoFrame *frame,Packet *packet) {
    (void)ctx;
    elapsed_job=0xfffffffc;
    lease=true;
    return gp_encode(&codec,frame,PHOTO_1080,packet);
}
static u8 transfer_packet[1024];
static u32 test_video(u32 op,u32 m) {
    Camera *c=&unit.camera;
    if(op=='s') {
        if(unit.camera.mode!=MENU && unit.camera.mode!=PHOTO) return 0;
        unit.board.expose=pinned_exposure;
        unit.board.still=encode_photo;
        if(m) {
            unit.camera.settings.prefs.detail=(m&1)!=0;
            unit.camera.settings.prefs.raw=(m&2)!=0;
            unit.camera.settings.prefs.photo_stamp=STAMP_TIME;
        }
        return (u32)(uintptr_t)&unit.video_frame;
    }
    if(op=='q') return captures;
    if(op=='u') return unit.catalog.count?unit.catalog.items[unit.catalog.count-1]:0xffff;
    if(op=='x') return unit.camera.notice==WRITE_ERROR;
    if(op=='v') {
        gp_ep0_end(&pipe);
        runtime_attach(&unit,false,true);
        step(0);
        unit.board.microphone=PCM_GP_144_DIV141;
        unit.board.webcam=(UsbIdentity){0xffff,0xfffd,100,10,true};
        unit.board.video=test_record;
        if(c->mode!=MENU || !storage_local(&unit.media)) return 0;
        press(DOWN);
        press(PLAY);
        press(SHUTTER);
        step(0);
        return c->mode;
    }
    if(op=='c') {
        if(c->mode==MOVIE || c->mode==PLAYBACK) {
            if(!gp_sound_end(&sound)) return 0;
            if(c->mode==MOVIE) press(PLAY);
            if(c->mode!=PLAYBACK) return 0;
            press(PLAY);
            if(c->mode!=VIDEO) return 0;
            press(POWER);
            runtime_remove(&unit);
        } else if(c->mode==RECORDING) {
            press(SHUTTER);
            step(0);
            if(c->mode!=VIDEO || c->media_count!=2) return 0;
            press(POWER);
            runtime_remove(&unit);
        } else {
            gp_ep0_end(&pipe);
            runtime_attach(&unit,false,true);
            step(0);
        }
        runtime_attach(&unit,true,m);
        step(0);
        if(!gp_ep0_begin(&pipe,&unit.usb,true)) return 0;
        return c->mode;
    }
    if(op=='b') {
        return gp_sound_prepare(&sound,(GpSoundBoard){&unit,audio_lease,millis,true}) &&
            gp_sound_start(&sound);
    }
    if(op=='t') {
        int16_t recorded[SOUND_SAMPLES];
        tick+=32;
        return gp_sound_interrupt(&sound) && gp_sound_service(&sound) &&
            gp_sound_record(&sound,recorded) && runtime_audio_in(&unit,recorded,SOUND_SAMPLES);
    }
    if(op=='l') {
        if(!gp_sound_end(&sound)) return 0;
        press(SHUTTER);
        step(0);
        if(c->mode!=VIDEO || c->media_count!=2) return 0;
        press(PLAY);
        if(c->mode!=PLAYBACK || !c->video_file) return 0;
        press(SHUTTER);
        if(c->mode!=MOVIE || !gp_sound_prepare(&sound,(GpSoundBoard){&unit,audio_lease,millis,false}))
            return 0;
        return play_chunk() && play_chunk() && play_chunk() && gp_sound_start(&sound);
    }
    if(op=='a') {
        tick+=32;
        if(!gp_sound_interrupt(&sound) || !gp_sound_service(&sound) || !play_chunk()) return 0;
        runtime_step(&unit,0,3);
        return c->mode==MOVIE || (m && c->mode==PLAYBACK);
    }
    if(op=='h') return (u32)(uintptr_t)&unit.video_frame;
    if(op=='i') return (u32)(uintptr_t)runtime_video_buffer(&unit,(FrameMode)m);
    if(op=='e') {
        elapsed_job=0xfffffffc;
        lease=true;
        return runtime_submit(&unit,(FrameMode)m,encode_packet,&codec);
    }
    if(op=='d') return usb_transmit(&unit.usb,transfer_packet,sizeof transfer_packet);
    if(op=='p') return (u32)(uintptr_t)transfer_packet;
    if(op=='f') {
        /* Isolated failure exercise. Only the harness resets the test fixture. */
        Packet packet={(const u8*)1,123};
        lease=m!=1;
        elapsed_job=0;
        GpJpeg isolated=codec;
        FrameMode target=m==2?CLIP_1080:CAMERA_240;
        if(gp_encode(&isolated,&unit.video_frame,target,&packet) ||
           packet.bytes || packet.data) return 0;
        if(isolated.stopped && gp_encode(&isolated,&unit.video_frame,target,&packet))
            return 0;
        return 1+isolated.stopped;
    }
    return 0;
}
