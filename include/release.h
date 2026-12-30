#ifndef HM_RELEASE_H
#define HM_RELEASE_H
#include "base.h"

/* A board profile is a measured combination, never a guess from a JPEG,
 * USB product or removable card. The first stage owns the public key. */
enum {
    FW_HEADER=256, FW_HEADER_BODY=192, FW_ABI=1, FW_PROFILES=8,
    FW_BANK_BYTES=512*1024, FW_CODE=4096, FW_MAX=FW_BANK_BYTES-FW_CODE
};
typedef struct {
    u16 board,sensor,display,flash_kib;
} Hardware;
typedef struct {
    Hardware hardware;
    const u8 *public_key;
    bool qualified;
} Trust;
typedef struct {
    u8 major,minor,patch;
    u32 build,bytes;
    u8 hash[64];
} Release;

typedef enum {
    FW_OK, FW_UNKNOWN, FW_HEADER_BAD, FW_SIGNATURE, FW_INCOMPATIBLE,
    FW_TRUNCATED, FW_HASH, FW_POWER, FW_STORAGE, FW_UNAPPROVED,
    FW_NOT_NEWER, FW_FALLBACK_MISSING, FW_PENDING, FW_TEST_FAILED
} Update;
Update release_header(Trust trust,const u8 *file,unsigned size,Release *result);
Update release_check(Trust trust,const u8 *file,unsigned size,Release *result);
bool release_same(const Release *a,const Release *b);
#endif
