#ifndef HM_USB_H
#define HM_USB_H
#include "usb_disk.h"
#include "camera.h"
#include "clock.h"
#include "release.h"
#include "remote.h"

/* Hardware supplies its authorized USB identity and measured power budget.
 * A hardware profile must never borrow a VID from a different product. */
typedef struct {
    u16 vendor,product,revision;
    u8 power_2ma;
    bool self_power;
} UsbIdentity;

typedef struct {
    u16 board,sensor;
    u8 major,minor,patch;
    u32 build,uptime,sequence;
    bool charging,external_power,confirmed_boot;
} UsbInfo;

enum { RECEIVE_IDLE, RECEIVING, RECEIVED, PRESENT_TO_OWNER, FW_FRAGMENT=496 };
typedef struct {
    u8 *buffer;
    Hardware target;
    u8 request[40];
    u32 length,received,checksum;
    unsigned stage;
} Download;
typedef struct {
    Download transfer;
    UsbDisk disk;
    UsbIdentity id;
    UsbInfo info;
    Rtc rtc;
    u32 clock_receipt,card_receipt;
    Camera *camera;
    Remote *remote;
    const u8 *frame;
    u32 length,sent;
    u8 address,configuration,alt,error,frame_id;
    bool webcam,fast,committed,loss;
} Usb;

bool usb_begin(Usb *u,Camera *camera,Volume *volume,UsbIdentity id,bool fast);
bool usb_end(Usb *u);
/* Take a snapshot before transferring ownership. A receipt is optional on
 * protected cards. Failure to publish it never authorizes extra access. */
bool usb_share(Usb *u,Camera *camera,Volume *volume,UsbIdentity id,bool fast,
               UsbInfo info,Rtc rtc,u8 work[CFG_V2],bool *published);
bool usb_receipt(Camera *c,Volume *v,UsbInfo info,u8 out[64]);
bool usb_valid_receipt(const u8 data[64]);
void usb_reset(Usb *u,bool fast);
/* Driver buffers a complete SETUP transaction and checks the direction.
 * Returns -1 for STALL. Apply the address after the status transaction. */
int usb_control(Usb *u,const u8 setup[8],const u8 *payload,unsigned length,u8 *reply,unsigned cap);
u32 usb_checksum(const u8 *p,unsigned n);
void usb_discard(Usb *u);
int usb_download(Usb *u,const u8 setup[8],const u8 *payload,u8 *reply);
bool usb_receive(Usb *u,const u8 *packet,unsigned count);
unsigned usb_transmit(Usb *u,u8 *packet,unsigned cap);
/* Accept a complete JPEG. The producer owns its buffer again once frame==NULL.
 * The controller requests one isochronous packet per service interval. */
bool usb_frame(Usb *u,const u8 *jpeg,u32 length);
void usb_missed(Usb *u);
#endif
