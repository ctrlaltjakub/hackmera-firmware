#ifndef HM_SD_H
#define HM_SD_H
#include "storage.h"

typedef enum { SD_OK,SD_NOREPLY,SD_CRC,SD_STATUS,SD_REMOVED,SD_IO,SD_PROTOCOL,SD_PROTECTED } SdResult;
typedef enum { NO_ACK,ACK_STATUS,ACK_BUSY,ACK_LONG,ACK_POWER,ACK_RCA,ACK_ECHO } SdReply;
/* Native SD bus. Numeric response words are high word first. The card's
 * 128-bit register starts with bits 127..96, before the final CRC byte. */
typedef struct {
    unsigned code;
    u32 argument;
    SdReply reply;
    u32 words[4];
    u8 *read;
    const u8 *write;
    u32 bytes;
} SdCommand;
typedef struct {
    void *user;
    bool (*present)(void *);
    bool (*configure)(void *,u32 max_hz,unsigned lanes,bool startup_clocks);
    bool (*wait_ms)(void *,unsigned);
    SdResult (*send)(void *,SdCommand *);
    unsigned lanes;
    u32 hz;
} SdBus;
typedef struct {
    SdBus bus;
    u32 address,sectors,hz;
    u32 id[4],csd[4];
    SdResult error;
    bool block_address,ready,readonly,wide;
} SdCard;

bool sd_start(SdCard *card,SdBus bus);
Blocks sd_device(SdCard *card);
#endif
