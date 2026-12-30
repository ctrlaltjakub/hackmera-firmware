#ifndef HM_INTERNAL_H
#define HM_INTERNAL_H
#include "base.h"

enum { POCKET_HEADER=256 };
/* This address space contains exactly two dedicated user-data slots. There
 * is deliberately no command to erase, address or program a firmware bank. */
typedef struct {
    void *user;
    u32 slot_bytes;
    bool (*get)(void *,unsigned slot,unsigned offset,void *,u32 count);
    bool (*put)(void *,unsigned slot,unsigned offset,const void *,u32 count);
    bool (*clear_slot)(void *,unsigned slot);
} Internal;
typedef struct {
    Internal io;
    u32 sequence[2],sizes[2],hashes[2];
    u8 order[2],count,empty;
} Pocket;
bool pocket_scan(Pocket *p,Internal io);
bool pocket_get(Pocket *p,unsigned item,u8 *jpeg,u32 space);
bool pocket_add(Pocket *p,const u8 *jpeg,u32 length);
bool pocket_delete(Pocket *p,unsigned item);
#endif
