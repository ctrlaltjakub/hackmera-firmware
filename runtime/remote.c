#include "runtime.h"

/* Opt in with an actual, stable Up at the main menu. File transfer and
 * camera operation are mutually exclusive for the entire USB attachment. */
bool remote_requested(const Runtime *r) {
    const Camera *c=&r->camera;
    if(!r->board.remote.vendor || !r->board.remote.product || !r->board.usb ||
       c->mode!=MENU || c->attached || c->job.action || r->keys.suppress) return false;
    for(int i=0;i<KEYS;i++)
        if(r->keys.key[i].raw!=(i==UP) || r->keys.key[i].stable!=(i==UP)) return false;
    return true;
}
bool remote_open(Runtime *r,u32 ms) {
    if(!remote_requested(r) || r->usb.camera) return false;
    Camera *c=&r->camera;
    r->remote_session++;
    if(!r->remote_session) ++r->remote_session;
    c->remote=c->attached=true;
    c->last_input=ms;
    if(!usb_begin(&r->usb,c,NULL,r->board.remote,r->high_speed)) goto fail;
    r->remote=(Remote){.session=r->remote_session,.clock=ms,.locked=true,.lcd=r->lcd};
    r->usb.remote=&r->remote;
    if(r->board.usb(r->board.user,&r->usb)) return true;
    r->board.usb(r->board.user,NULL);
    usb_end(&r->usb);
fail:
    c->remote=c->attached=false;
    return false;
}

static bool permitted(const Camera *c,Button key,bool held) {
    /* Firmware review can only happen off USB. Final destructive approval
     * is always a physical press, even if the phone selected the row. */
    if(c->mode>=REVIEW_UPDATE || c->mode==SHUTDOWN || c->mode==ASLEEP ||
       c->mode==USB_CARD || c->mode==USB_WEBCAM) return false;
    if(c->mode==CONFIRM && c->choice && (key==PLAY || key==SHUTTER)) return false;
    if(!held) return true;
    return key==POWER || (key==PLAY && (c->mode==PHOTO || c->mode==PLAYBACK)) ||
        (c->mode==PHOTO && key==UP);
}

/* No virtual switches are held between polls. Losing a cable can never
 * synthesize a shutter release. Local input always wins a collision. */
bool remote_step(Runtime *r,u32 ms,bool physical) {
    Remote *v=r->usb.remote;
    if(!v) return false;
    Camera *c=&r->camera;
    v->clock=ms;
    v->locked=physical || r->keys.suppress || c->job.action!=NO_WORK;
    if(v->locked) v->interrupted=true;
    if(v->result!=REMOTE_PENDING) return false;
    if(v->interrupted) v->result=REMOTE_BUSY;
    else if(c->mode!=v->expected || ms-v->issued>1500) v->result=REMOTE_CHANGED;
    else if(!permitted(c,v->button,v->held)) v->result=REMOTE_LOCAL;
    else {
        camera_key(c,v->button,v->held,ms);
        v->result=REMOTE_APPLIED;
        return true;
    }
    return false;
}
