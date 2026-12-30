#ifndef HM_USB_DISK_H
#define HM_USB_DISK_H
#include "storage.h"

/* Process complete endpoint packets on the same thread as the card owner.
 * The controller must not acknowledge an IN packet twice after a lost ACK.
 * Only call disk_in once the endpoint has room to retain that packet. */
typedef enum { BOT_OFF, BOT_COMMAND, BOT_IN, BOT_OUT, BOT_STATUS, BOT_RESET } BotPhase;
enum { HALT_IN=1, HALT_OUT=2 };
typedef struct {
    Volume *card;
    u32 session,tag,residue,left,sector,done,packet;
    BotPhase phase;
    u8 halt,status,key,asc,ascq;
    bool prevented,ejected,stopped,reading,clear_sense;
    u8 block[512];
} UsbDisk;
bool disk_attach(UsbDisk *d,Volume *card,unsigned packet);
bool disk_detach(UsbDisk *d);
void disk_reset(UsbDisk *d,bool bus_reset);
void disk_clear_halt(UsbDisk *d,unsigned pipe);
bool disk_out(UsbDisk *d,const u8 *p,unsigned n);
unsigned disk_in(UsbDisk *d,u8 *p,unsigned capacity);
#endif
