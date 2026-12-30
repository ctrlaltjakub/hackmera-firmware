#include "runtime.h"

_Static_assert(sizeof(Runtime)<4u*1024*1024,"Reserve half of RAM for board buffers and stacks");
static u32 now(Runtime *r) { return r->board.milliseconds(r->board.user); }
static void time_sample(Runtime *r) {
    Clock t;
    if(rtc_read(r->board.rtc,&t)) r->camera.now=r->media.clock=t;
    r->last_clock=now(r);
}
static void warn(Runtime *r,Notice n) {
    r->camera.notice=n;
    r->camera.notice_until=now(r)+2200;
}
static void display(Runtime *r) {
    if(!r->board.display) return;
    draw(&r->camera,r->lcd,r->view_ok?r->view:NULL);
    r->board.display(r->board.user,r->lcd);
    r->paint=now(r);
}
static bool load_card(Runtime *r) {
    Camera *c=&r->camera;
    c->card=false;
    c->media_count=0;
    if(!storage_local(&r->media) || !library_scan(&r->catalog,&r->media)) return false;
    bool recovered=!storage_writable(&r->media) || library_recover(&r->catalog);
    c->card=true;
    c->media_count=r->catalog.count;
    c->dirty=false;
    r->report_bad_settings=!library_settings(&r->media,&c->settings,r->settings);
    if(r->report_bad_settings) settings_init(&c->settings);
    if(!recovered || r->report_bad_settings || !storage_writable(&r->media)) warn(r,CHECK_CARD);
    return true;
}
bool runtime_insert(Runtime *r,Blocks card) {
    if(r->slot || r->camera.attached || r->camera.job.action!=NO_WORK) return false;
    r->slot=true;
    if(!storage_begin(&r->media,card,r->camera.now) || !storage_mount(&r->media) || !load_card(r)) {
        warn(r,CHECK_CARD);
        return false;
    }
    return true;
}
static void close_clip(Runtime *r) {
    if(r->source.volume) source_close(&r->source);
}
void runtime_remove(Runtime *r) {
    if(!r->slot) return;
    Camera *c=&r->camera;
    if(r->usb.camera && !r->usb.remote) {
        if(r->board.usb) r->board.usb(r->board.user,NULL);
        /* Removal invalidates the block target before any remount attempt. */
        storage_lost(&r->media);
        usb_end(&r->usb);
    } else {
        storage_lost(&r->media);
        remote_reset(r->usb.remote);
    }
    if((c->mode==RECORDING || c->mode==FINISHING) && r->board.video) r->board.video(r->board.user,false);
    r->source.volume=r->recorder.file.volume=NULL;
    r->package_size=0;
    r->slot=r->view_ok=r->published=false;
    c->card=c->dirty=false;
    c->job.action=NO_WORK;
    c->media_count=r->pocket.count;
    c->current=0;
    settings_init(&c->settings);
    if(c->mode!=SHUTDOWN && c->mode!=ASLEEP) c->mode=MENU;
    warn(r,NEED_CARD);
}
static bool store(Runtime *r) {
    Camera *c=&r->camera;
    if(!c->dirty || !c->card) return true;
    if(r->report_bad_settings || !library_store(&r->media,&c->settings)) {
        warn(r,WRITE_ERROR);
        return false;
    }
    c->dirty=false;
    return true;
}
bool runtime_start(Runtime *r,Board board,Blocks *card,int battery) {
    if(!r || !board.milliseconds) return false;
    /* Do not clear the large image buffers at boot. Every valid buffer has
     * a producer and length. Stale data never reaches the display or USB. */
    clear(r,offsetof(Runtime,lcd));
    r->board=board;
    r->remote_session=board.info.sequence;
    r->sampling=NORMAL_VIEW;
    Camera *c=&r->camera;
    camera_init(c);
    if(board.rtc.first_year>=2000 && board.rtc.first_year<=2099)
        c->first_year=board.rtc.first_year;
    c->battery=battery;
    r->effect=-1;
    time_sample(r);
    r->stamp=now(r);
    if(board.pocket.get && pocket_scan(&r->pocket,board.pocket)) c->media_count=r->pocket.count;
    if(card) runtime_insert(r,*card);
    if(board.sensor.get) r->kind=identify_cold(&r->board.sensor,r->sensors);
    if(r->kind!=UNIDENTIFIED && board.start && board.expose && battery!=0)
        c->sensor_ready=board.start(board.user,r->kind);
    r->board.info.sensor=r->kind==SUPERPIX_140A?SP_ID:r->kind==OMNIVISION_9732?OV_ID:0;
    camera_on(c,now(r));
    display(r);
    return c->sensor_ready;
}
static bool updates(const Runtime *r) {
    const Board *b=&r->board;
    if(!b->loader || !b->running || b->running->trial || !b->info.confirmed_boot ||
       !b->loader->trust.qualified || !b->loader->trust.public_key || !b->info.board ||
       !b->loader->banks.power_ok || !b->loader->banks.read || !b->loader->banks.page ||
       !b->loader->banks.erase_bank || !r->camera.sensor_ready) return false;
    Hardware h=b->loader->trust.hardware;
    return h.board==b->info.board && h.sensor==b->info.sensor && h.display && h.flash_kib>=2048 &&
        b->running->release.build==b->info.build;
}
static void start_usb(Runtime *r) {
    Camera *c=&r->camera;
    if(!c->attached || r->usb.camera || (c->mode!=USB_CARD && c->mode!=USB_WEBCAM)) return;
    UsbInfo info=r->board.info;
    info.uptime=(now(r)-r->stamp)/1000;
    bool ok=false;
    r->published=false;
    if(c->mode==USB_CARD) {
        close_clip(r);
        bool save=store(r) && !r->report_bad_settings;
        time_sample(r);
        ok=usb_share(&r->usb,c,&r->media,r->board.drive,r->high_speed,info,
            r->board.rtc,save?r->settings:NULL,&r->published);
    } else if(!r->slot) {
        ok=usb_begin(&r->usb,c,NULL,r->board.webcam,r->high_speed);
        if(ok) r->usb.info=info;
    }
    if(ok && r->published && updates(r)) {
        r->usb.transfer.buffer=r->jpeg;
        r->usb.transfer.target=r->board.loader->trust.hardware;
    }
    if(ok && r->board.usb && r->board.usb(r->board.user,&r->usb)) return;
    if(ok) {
        if(r->board.usb) r->board.usb(r->board.user,NULL);
        usb_end(&r->usb);
        if(r->slot) load_card(r);
    }
    c->mode=MENU;
    warn(r,c->sensor_ready?CHECK_CARD:BAD_SENSOR);
}
void runtime_attach(Runtime *r,bool connected,bool high_speed) {
    Camera *c=&r->camera;
    if(c->attached==connected) return;
    r->package_size=0;
    if(connected && remote_requested(r)) {
        r->high_speed=high_speed;
        bool started=remote_open(r,now(r));
        clear(&r->keys,sizeof r->keys);
        r->keys.suppress=true;
        r->keys.key[POWER].changed=now(r);
        if(!started) warn(r,CHECK_CARD);
        display(r);
        return;
    }
    if(!connected && r->usb.remote) {
        r->board.usb(r->board.user,NULL);
        usb_end(&r->usb);
        c->remote=c->attached=false;
        c->last_input=now(r);
        return;
    }
    clear(&r->keys,sizeof r->keys);
    if(!connected && r->usb.camera) {
        if(r->board.usb) r->board.usb(r->board.user,NULL);
        bool card=!r->usb.webcam;
        u32 incoming=r->usb.transfer.stage==PRESENT_TO_OWNER?r->usb.transfer.length:0;
        bool ok=usb_end(&r->usb);
        camera_attached(c,false,now(r));
        r->published=false;
        if(card && (!ok || !load_card(r))) {
            c->media_count=0;
            c->card=false;
            warn(r,CHECK_CARD);
        } else if(card && incoming && updates(r) && !r->report_bad_settings) {
            Release offer;
            if(c->battery!=3) warn(r,LOW_BATTERY);
            else if(release_check(r->board.loader->trust,r->jpeg,incoming,&offer)!=FW_OK ||
                    offer.build<=r->board.info.build) warn(r,UPDATE_FAILED);
            else {
                r->package_size=incoming;
                camera_offer(c,offer.major,offer.minor,offer.patch,now(r));
                r->keys.suppress=true;
                r->keys.key[POWER].changed=now(r);
            }
        }
    } else {
        r->high_speed=high_speed;
        camera_attached(c,connected,now(r));
        if(connected) start_usb(r);
    }
    display(r);
}
static bool collect(void *ctx,const void *data,u32 n) {
    Runtime *r=ctx;
    if(n>sizeof r->jpeg-r->encoded) return false;
    bytes(r->jpeg+r->encoded,data,n);
    r->encoded+=n;
    return true;
}
static bool packet_in_frame(const VideoFrame *frame,Packet result) {
    return result.data && result.bytes>=4 && result.bytes<=VIDEO_SCAN+1024 &&
        (uintptr_t)result.data>=(uintptr_t)frame->prefix+VIDEO_GUARD &&
        (uintptr_t)result.data<=(uintptr_t)frame->suffix-result.bytes &&
        read16(result.data)==0xd8ff && read16(result.data+result.bytes-2)==0xd9ff;
}
static bool separate_raw(const Runtime *r,const u8 *raw) {
    uintptr_t a=(uintptr_t)r,b=(uintptr_t)raw;
    return a>b ? a-b>=SENSOR_BYTES : b-a>=sizeof *r;
}
static Notice expose(Runtime *r) {
    Camera *c=&r->camera;
    if(r->slot && !storage_writable(&r->media)) return CHECK_CARD;
    if(!r->slot && !r->pocket.empty) return NO_SPACE;
    time_sample(r);
    u32 start=now(r);
    Shot shot;
    shutter(&shot,c,r->kind==SUPERPIX_140A?8:12,r->dim);
    if(!c->sensor_ready) return BAD_SENSOR;
    const u8 *raw=r->board.expose(r->board.user,shot.flash,r->raw);
    if(!raw || (raw!=r->raw && !separate_raw(r,raw))) return BAD_SENSOR;
    if(c->card && r->board.still && raw!=r->raw) {
        /* The sensor keeps this exposure intact until its DNG and JPEG
         * are committed. The codec borrows the entire image workspace. */
        VideoFrame *f=&r->video_frame;
        Packet packet={0};
        if(!develop(&shot,raw,f->plane,&r->scratch) ||
           !enlarge_still(f,shot.width,&r->enlargement) ||
           !r->board.still(r->board.user,f,&packet) ||
           !packet_in_frame(f,packet)) return WRITE_ERROR;
        return library_compressed(&r->catalog,&shot,raw,packet.data,packet.bytes,now(r)-start);
    }
    if(!develop(&shot,raw,r->gp,&r->scratch)) return WRITE_ERROR;
    if(c->card) return library_photo(&r->catalog,&shot,raw,r->gp,now(r)-start);
    /* Encode only in RAM until it fits. Never repeat the exposure or write
     * an incomplete JPEG to an internal slot. The card path is unchanged. */
    u32 space=r->pocket.io.slot_bytes-POCKET_HEADER;
    for(unsigned scale=1;scale<=64;scale*=2) {
        r->encoded=0;
        if(write_jpeg_scaled((Stream){r,collect,NULL,NULL},&shot,r->gp,shot.width,3*shot.width/4,
                             960,720,scale) && r->encoded<=space)
            return pocket_add(&r->pocket,r->jpeg,r->encoded)?OK:WRITE_ERROR;
    }
    return NO_SPACE;
}
static bool local_seek(void *ctx,u32 pos) {
    Runtime *r=ctx;
    if(pos>r->encoded) return false;
    r->cursor=pos;
    return true;
}
static bool local_read(void *ctx,void *dst,u32 n) {
    Runtime *r=ctx;
    if(n>r->encoded-r->cursor) return false;
    bytes(dst,r->jpeg+r->cursor,n);
    r->cursor+=n;
    return true;
}
static bool play(Runtime *r,u32 item,bool resume) {
    if(resume && r->source.volume) {
        r->played_at=now(r)-r->elapsed;
        return true;
    }
    bool clip=false;
    if(!library_open(&r->catalog,item,&r->source,&clip)) return false;
    bool ok=clip && timeline_open(&r->timeline,source_stream(&r->source),f_size(&r->source.object));
    if(!ok) close_clip(r);
    else {
        r->played_at=now(r);
        r->elapsed=0;
    }
    return ok;
}
static Notice load_file(Runtime *r,u32 item) {
    Camera *c=&r->camera;
    bool video=false,ok=false;
    r->view_ok=false;
    close_clip(r);
    if(!r->slot) {
        if(pocket_get(&r->pocket,item,r->jpeg,sizeof r->jpeg)) {
            r->encoded=r->pocket.sizes[r->pocket.order[item]];
            r->cursor=0;
            ok=lcd_jpeg(&r->decoder,(Stream){r,NULL,local_seek,local_read},0,r->encoded,r->view);
        }
    } else if(library_open(&r->catalog,item,&r->source,&video)) {
        Stream file=source_stream(&r->source);
        u32 length=f_size(&r->source.object);
        if(video) ok=timeline_open(&r->timeline,file,length) &&
            timeline_frame(&r->timeline,&r->decoder,r->view)==FRAME_DRAWN;
        else ok=lcd_jpeg(&r->decoder,file,0,length,r->view);
        ok=source_close(&r->source) && ok;
    }
    c->video_file=video && ok;
    r->view_ok=ok;
    return ok?OK:READ_ERROR;
}
static void movie_tick(Runtime *r,u32 ms) {
    if(r->camera.mode!=MOVIE || !r->source.volume) return;
    Timeline *t=&r->timeline;
    r->elapsed=ms-r->played_at;
    uint64_t frame=(uint64_t)r->elapsed*t->rate/(1000ull*t->scale);
    if(frame>t->frame+4u && frame<t->frames) timeline_to(t,r->elapsed);
    if(frame<t->frame) return;
    FrameResult event=timeline_frame(t,&r->decoder,r->view);
    if(event==FRAME_DRAWN) r->view_ok=true;
    if(event==FRAME_DONE || event==FRAME_FAILED) {
        close_clip(r);
        camera_movie_end(&r->camera,ms);
        if(event==FRAME_FAILED) warn(r,READ_ERROR);
    }
}
static Notice erase(Runtime *r,Job work) {
    bool all=work.action==DELETE_ALL;
    if(r->slot) return (all?library_clear(&r->catalog):library_delete(&r->catalog,work.item))?OK:WRITE_ERROR;
    if(!all) return pocket_delete(&r->pocket,work.item)?OK:WRITE_ERROR;
    while(r->pocket.count) if(!pocket_delete(&r->pocket,r->pocket.count-1)) return WRITE_ERROR;
    return OK;
}
static Notice begin_movie(Runtime *r) {
    if(r->board.microphone!=PCM_16000 && r->board.microphone!=PCM_GP_144_DIV141) return BAD_SENSOR;
    r->audio=(Microphone){0};
    if(!r->board.video || !r->board.video(r->board.user,true)) return BAD_SENSOR;
    if(!library_record(&r->catalog,&r->recorder,1440,1080)) {
        r->board.video(r->board.user,false);
        return WRITE_ERROR;
    }
    r->failed=false;
    return OK;
}
static Notice finish_movie(Runtime *r) {
    if(r->board.video) r->board.video(r->board.user,false);
    /* At low frame rates the last real JPEG can precede the final sound
     * packet. Hold it through the end of the audio rather than cutting the
     * video early. In silent mode, stop at the request, not the end of I/O. */
    Movie *m=&r->recorder.movie;
    if(!r->failed && r->audio.started) {
        int16_t tail[MIC_RADIUS+1];
        unsigned count=microphone_finish(&r->audio,tail);
        if(!count || !movie_audio(m,tail,count)) r->failed=true;
    }
    u32 frames=m->samples?(u32)(((uint64_t)m->samples*30+15999)/16000):
        (u32)(((uint64_t)(r->camera.entered-r->camera.record_at)*30+999)/1000);
    if(!m->frames || frames>m->frames+30) r->failed=true;
    while(!r->failed && m->frames<frames) if(!movie_frame(m,NULL,0)) r->failed=true;
    bool ok=library_stop(&r->catalog,&r->recorder);
    return ok && !r->failed?OK:WRITE_ERROR;
}
static bool approved(void *ctx,const Release *from,const Release *to) {
    const Runtime *r=ctx;
    const Camera *c=&r->camera;
    return c->mode==INSTALLING && c->job.action==APPLY_UPDATE && !c->attached &&
        c->battery==3 && r->package_size==to->bytes+FW_HEADER && r->board.info.build==from->build &&
        c->upgrade[0]==to->major && c->upgrade[1]==to->minor && c->upgrade[2]==to->patch;
}
static Notice action(Runtime *r,Job work) {
    Camera *c=&r->camera;
    if(r->slot && !storage_writable(&r->media) &&
       (work.action==START_VIDEO || work.action==DELETE_ONE ||
        work.action==DELETE_ALL || work.action==FORMAT)) return CHECK_CARD;
    switch(work.action) {
    case APPLY_UPDATE: {
        if(!r->package_size || !updates(r) || !storage_writable(&r->media) ||
           !store(r) || !storage_flush(&r->media)) return UPDATE_FAILED;
        if(c->battery!=3) return LOW_BATTERY;
        Loader loader=*r->board.loader;
        loader.accept=approved;
        loader.context=r;
        Update result=boot_stage(&loader,r->board.running,r->jpeg,r->package_size);
        return result==FW_OK?OK:result==FW_POWER?LOW_BATTERY:UPDATE_FAILED;
    }
    case TAKE_PHOTO: return expose(r);
    case START_VIDEO: return begin_movie(r);
    case STOP_VIDEO: return finish_movie(r);
    case LOAD_FILE: return load_file(r,work.item);
    case PLAY_MOVIE: return play(r,work.item,c->mode==PAUSED)?OK:READ_ERROR;
    case PAUSE_MOVIE: r->elapsed=now(r)-r->played_at;return OK;
    case STOP_MOVIE: close_clip(r);return OK;
    case DELETE_ONE: case DELETE_ALL: return erase(r,work);
    case FORMAT:
        if(!storage_format(&r->media,true) || !library_folders(&r->media) ||
           !library_scan(&r->catalog,&r->media)) return WRITE_ERROR;
        c->settings.config_slot=0;
        r->report_bad_settings=false;
        return library_seed(&r->media,&c->settings,r->settings)?OK:WRITE_ERROR;
    case SAVE_CLOCK: {
        Clock actual;
        if(!rtc_update(r->board.rtc,c->edit,&actual)) return CLOCK_ERROR;
        c->edit=r->media.clock=actual;return OK;
    }
    case END_SESSION:
        close_clip(r);
        return store(r) && (!c->card || storage_flush(&r->media))?OK:WRITE_ERROR;
    default: return READ_ERROR;
    }
}
void runtime_step(Runtime *r,unsigned keys,int battery) {
    Camera *c=&r->camera;
    u32 ms=now(r);
    Mode previous=c->mode;
    c->battery=battery;
    if(r->usb.camera && !r->usb.remote) {
        r->usb.info.uptime=(ms-r->stamp)/1000;
        return;
    }
    if(ms-r->last_clock>=1000) time_sample(r);
    bool local=keys || r->keys.suppress;
    for(int i=0;i<KEYS;i++)
        local|=r->keys.key[i].raw || r->keys.key[i].stable;
    camera_buttons(c,&r->keys,keys,ms);
    bool changed=remote_step(r,ms,local);
    camera_tick(c,ms);
    /* Entering a mode clears old messages, including mount warnings raised
     * before the logo. Show a fresh warning on the first usable screen. */
    if(previous==SPLASH && (c->mode==MENU || c->mode==PHOTO || c->mode==VIDEO) &&
       !c->notice && r->slot && (r->report_bad_settings || !storage_writable(&r->media)))
        warn(r,CHECK_CARD);
    if(r->failed && c->mode==RECORDING) camera_key(c,SHUTTER,false,ms);
    if(c->job.action!=NO_WORK) {
        Job work=c->job;
        if(c->mode==SAVING || c->mode==FINISHING || c->mode==INSTALLING) display(r);
        Notice result=action(r,work);
        camera_finished(c,work,result,now(r));
        if(work.action==END_SESSION) {
            if(r->board.power_down) r->board.power_down(r->board.user);
            return;
        }
        if(work.action==DELETE_ALL || work.action==DELETE_ONE || work.action==STOP_VIDEO || work.action==TAKE_PHOTO)
            c->media_count=r->slot?r->catalog.count:r->pocket.count;
    }
    if(c->mode!=PHOTO) {
        r->have_frame=false;
        r->meter=(Meter){0};
        r->spare=0;
        r->dim=false;
    }
    if(c->mode!=REVIEW_UPDATE) r->package_size=0;
    if(c->attached) start_usb(r);
    if((!r->usb.camera || r->usb.remote) && c->dirty && c->card && ms-c->last_input>=900 &&
        !r->media.open_files && !r->report_bad_settings) {
        if(!store(r)) r->report_bad_settings=true;
    }
    if(c->sound>=0) {
        if(c->mode!=MOVIE && c->mode!=RECORDING) { r->effect=c->sound;r->sound_pos=0; }
        c->sound=-1;
    }
    movie_tick(r,ms);
    if(changed || previous!=c->mode || ms-r->paint>=33) display(r);
}
bool runtime_preview(Runtime *r,u8 gp[PREVIEW_SIZE],bool dark) {
    Mode mode=r->camera.mode;
    if(mode!=PHOTO && mode!=VIDEO && mode!=RECORDING) return false;
    r->dim=dark;
    r->view_ok=compose_preview(mode==PHOTO?&r->camera.settings:NULL,gp,r->view,&r->scratch);
    return r->view_ok;
}
/* No exposure command is returned for a stale or unsettled frame. The
 * caller owns the sensor and reports actual latched integration values. */
bool runtime_raw(Runtime *r,LiveFrame frame,ReadingPlan *out) {
    if(!out) return false;
    *out=(ReadingPlan){0};
    if(!r || r->camera.mode!=PHOTO || !r->camera.sensor_ready || r->published ||
       !frame.data || frame.bytes!=SENSOR_BYTES || !timing_ok(frame.timing,frame.actual)) return false;
    if(r->have_frame && (frame.serial==r->serial || (frame.serial-r->serial)>0x7fffffffu))
        return false;
    u32 start=now(r);
    ReadingPlan plan={.next=frame.actual,.dark=r->meter.use_flash};
    Meter meter=r->meter;
    if(frame.settled && !meter_scene(&meter,frame.data,frame.bytes,frame.timing,frame.actual,&plan))
        return false;
    if(!raw_preview(frame.data,frame.bytes,r->gp,&r->scratch,r->sampling) ||
       !runtime_preview(r,r->gp,plan.dark)) return false;
    r->meter=meter;
    r->have_frame=true;
    r->serial=frame.serial;
    *out=plan;
    /* Prefer the normal sampler. Back off promptly on a busy camera and
     * only increase cost after a sustained run with enough headroom. */
    u32 ms=now(r)-start;
    if(ms>75 && r->sampling>QUICK_VIEW) {
        r->sampling--;
        r->spare=0;
    } else if(ms && ms<20 && r->sampling<FINE_VIEW) {
        if(++r->spare>=12) {r->sampling++;r->spare=0;}
    } else r->spare=0;
    return true;
}
bool runtime_packet(Runtime *r,const u8 *jpeg,u32 size) {
    if(r->camera.mode!=RECORDING || r->failed) return false;
    Movie *m=&r->recorder.movie;
    u32 due=(u32)((uint64_t)(now(r)-r->camera.record_at)*30/1000);
    if(due<m->frames) return true;
    if(due>m->frames+30) { r->failed=true;return false; }
    while(m->frames && m->frames<due) if(!movie_frame(m,NULL,0)) { r->failed=true;return false; }
    if(!movie_frame(m,jpeg,size)) r->failed=true;
    /* A delayed first packet is also the only available opening frame. */
    while(!r->failed && m->frames<=due) if(!movie_frame(m,NULL,0)) r->failed=true;
    if(!r->failed && !library_checkpoint(&r->recorder)) r->failed=true;
    return !r->failed;
}
_Static_assert(sizeof(VideoFrame)<=SENSOR_BYTES+FRAME_SPACE+IMAGE_SPACE,"Video storage exceeds still workspace");
VideoFrame *runtime_video_buffer(Runtime *r,FrameMode mode) {
    if(!r || r->failed) return NULL;
    if(mode==CLIP_1080)
        return r->camera.mode==RECORDING && !r->published?&r->video_frame:NULL;
    const Usb *u=&r->usb;
    if(r->camera.mode!=USB_WEBCAM || !u->webcam || !u->configuration || !u->alt ||
       !u->committed || u->frame || mode!=(u->fast?CAMERA_720:CAMERA_240)) return NULL;
    return &r->video_frame;
}
bool runtime_submit(Runtime *r,FrameMode mode,
        bool (*encode)(void *,VideoFrame *,FrameMode,Packet *),void *user) {
    VideoFrame *frame=runtime_video_buffer(r,mode);
    if(!frame || !encode) return false;
    if(mode==CLIP_1080) {
        Shot shot;
        shutter(&shot,&r->camera,r->kind==SUPERPIX_140A?8:12,false);
        apply_stamp(&shot,frame->plane,1440,1080,true);
    }
    Packet result={0};
    if(!encode(user,frame,mode,&result) || runtime_video_buffer(r,mode)!=frame ||
       !packet_in_frame(frame,result)) return false;
    return mode==CLIP_1080?runtime_packet(r,result.data,result.bytes):
        usb_frame(&r->usb,result.data,result.bytes);
}
bool runtime_video(Runtime *r,u8 *gp,int w,int h) {
    if(r->camera.mode!=RECORDING || !gp || w<320 || w>1440 || w*3!=h*4 || (w|h)&1) return false;
    Shot shot;
    shutter(&shot,&r->camera,r->kind==SUPERPIX_140A?8:12,false);
    apply_stamp(&shot,gp,w,h,true);
    r->encoded=0;
    return write_jpeg((Stream){r,collect,NULL,NULL},NULL,gp,w,h,1440,1080) &&
        runtime_packet(r,r->jpeg,r->encoded);
}
bool runtime_audio_in(Runtime *r,const int16_t *samples,u32 count) {
    if(r->camera.mode!=RECORDING || r->failed) return false;
    Movie *movie=&r->recorder.movie;
    if(!samples || !count || count>16000) r->failed=true;
    else if(r->board.microphone==PCM_16000) r->failed=!movie_audio(movie,samples,count);
    else if(r->board.microphone==PCM_GP_144_DIV141) {
        int16_t adjusted[MIC_OUTPUT];
        while(count && !r->failed) {
            unsigned n=count>MIC_BLOCK?MIC_BLOCK:count;
            unsigned made=microphone_feed(&r->audio,samples,n,adjusted);
            if(made && !movie_audio(movie,adjusted,made)) r->failed=true;
            samples+=n;
            count-=n;
        }
    } else r->failed=true;
    return !r->failed;
}
unsigned runtime_audio_out(Runtime *r,int16_t *pcm,unsigned capacity) {
    if(!pcm || !capacity || capacity>16000) return 0;
    if(r->camera.mode==MOVIE && r->source.volume) {
        int n=timeline_audio(&r->timeline,pcm,capacity);
        return n>0?(unsigned)n:0;
    }
    if(r->camera.mode==PAUSED || r->camera.mode==RECORDING) return 0;
    int count=sfx(r->effect,r->sound_pos,pcm,capacity);
    r->sound_pos+=count;
    if(!count) r->effect=-1;
    return count;
}
