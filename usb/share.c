#include "usb.h"
#include "library.h"

/* A card can move between cameras. These are connection records, never
 * installation permits. Keep at least one previous record during a write. */
static bool publish(Camera *c,Volume *v,UsbInfo *info,u32 *checksum) {
    static const char *names[]={"HMUSB0.ID","HMUSB1.ID"};
    u8 prior[2][64],next[64];
    bool occupied[2]={false,false};
    u32 newest=0;
    for(unsigned i=0;i<2;i++) {
        FRESULT st=f_stat(names[i],NULL);
        if(st==FR_NO_FILE) continue;
        if(st!=FR_OK || !library_read_fixed(v,names[i],prior[i],64) || !usb_valid_receipt(prior[i])) return false;
        u32 seq=read32(prior[i]+20);
        if((seq&1)!=i) return false;
        occupied[i]=true;
        if(!newest || (int32_t)(seq-newest)>0) newest=seq;
    }
    u32 serial=newest+1;
    if(!serial) serial=2;
    unsigned slot=serial&1;
    UsbInfo receipt=*info;
    receipt.sequence=serial;
    if(!usb_receipt(c,v,receipt,next) ||
       !library_publish(v,names[slot],occupied[slot]?prior[slot]:NULL,next,64)) return false;
    *checksum=read32(next+60);
    *info=receipt;
    return true;
}
bool usb_share(Usb *u,Camera *c,Volume *v,UsbIdentity id,bool fast,
               UsbInfo info,Rtc rtc,u8 work[CFG_V2],bool *published) {
    if(published) *published=false;
    if(!u || !c || !c->attached || c->mode!=USB_CARD || !c->card || !v ||
       !id.vendor || !id.product || id.power_2ma>250 || !storage_local(v) || v->open_files) return false;
    bool ok=false;
    u32 checksum=0;
    info.sequence=0;
    if(storage_writable(v) && work && library_folders(v) && (c->settings.config_slot || library_seed(v,&c->settings,work)))
        ok=publish(c,v,&info,&checksum);
    if(!usb_begin(u,c,v,id,fast)) return false;
    u->info=info;
    u->rtc=rtc;
    u->card_receipt=checksum;
    if(published) *published=ok;
    return true;
}
