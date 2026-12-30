#ifndef HM_STORAGE_H
#define HM_STORAGE_H
#include "settings.h"
/* The owner switches only between completed commands on a single event loop.
 * Neither the interrupt handler nor the USB endpoint calls into FatFs. */
typedef struct {
    void *user;
    u32 count;
    bool (*present)(void *);
    bool (*read)(void *,u32,void *,u32);
    bool (*write)(void *,u32,const void *,u32);
    bool (*sync)(void *);
} Blocks;
typedef enum { UNMOUNTED, CAMERA_ACCESS, COMPUTER_ACCESS, IO_STOP } Ownership;
typedef struct {
    Blocks io;
    Clock clock;
    u32 session,open_files;
    Ownership owner;
    bool mounted,readonly,changed,unsafe,writing;
    /* Never clear a pre-existing warning from a phone, PC or older camera. */
    bool exfat,needs_check,mark_owned;
} Volume;
bool storage_begin(Volume *v,Blocks media,Clock t);
bool storage_mount(Volume *v);
bool storage_format(Volume *v,bool confirmed);
bool storage_host(Volume *v);
bool storage_flush(Volume *v);
/* Close a healthy, exclusively local volume before a software restart. */
bool storage_end(Volume *v);
bool storage_read(Volume *v,u32 start,void *buffer,u32 count);
bool storage_write(Volume *v,u32 start,const void *buffer,u32 count);
bool storage_return(Volume *v,bool orderly);
bool storage_free(Volume *v,u32 *sectors);
bool storage_writable(const Volume *v);
bool storage_local(const Volume *v);
void storage_lost(Volume *v);
#endif
