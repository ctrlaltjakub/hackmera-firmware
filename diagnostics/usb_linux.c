/* Linux host adapter. It only issues one kind of unclaimed device-level
 * read. No bulk transfers, reset, interface claim, or driver detach. */
#include <errno.h>
#include <linux/usbdevice_fs.h>
#include <sys/ioctl.h>
#include "live.h"

static int receive(int fd,unsigned op,unsigned value,u8 result[LAB_BYTES]) {
    if(fd<0 || !result || value>65535) {
        errno=EINVAL;
        return -1;
    }
    struct usbdevfs_ctrltransfer transfer={
        .bRequestType=0xc0, .bRequest=op, .wValue=value, .wIndex=LAB_TAG,
        .wLength=LAB_BYTES, .timeout=600, .data=result
    };
    return ioctl(fd,USBDEVFS_CONTROL,&transfer);
}

int lab_get(int fd,unsigned op,unsigned value,u8 result[LAB_BYTES]) {
    if(op<LAB_PING || op>LAB_PIXELS ||
       (op==LAB_RENDER && value) || (op==LAB_PIXELS && value>=LCD_W*LCD_H/16) ||
       (op==LAB_KEYS && value>3) || (op==LAB_SOUND && value>=5*4096)) {
        errno=EINVAL;
        return -1;
    }
    return receive(fd,op,value,result);
}

/* Separate RUN1 session. 0x72 selects a test cycle here. The original
 * lab uses the same number for one of four input banks. */
int lab_trial_get(int fd,unsigned op,unsigned value,u8 result[LAB_BYTES]) {
    if((op==0x70 && (!value || value==0x1995)) || (op==0x71 && value) ||
       (op==0x72 && value<12) || (op==0x73 && value<6) || (op==0x78 && !value))
        return receive(fd,op,value,result);
    errno=EINVAL;
    return -1;
}
