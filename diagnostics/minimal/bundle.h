#ifndef HM_TEST_BUNDLE_H
#define HM_TEST_BUNDLE_H
#include "minimal.h"

/* The returning fixture has one cluster. The independent takeover fixture
 * has two, and its own journal takes over after the one-time claim.
 * Both reserve the last two sectors for the loader. No flash writer. */
#ifdef MINI_CHAIN_TEST
enum { BUNDLE_SECTORS=128 };
#else
enum { BUNDLE_SECTORS=64 };
#endif
enum { CLAIM_AT=BUNDLE_SECTORS-2, RESULT_AT=BUNDLE_SECTORS-1 };

/* One signed test program.
 * The file has no provision for selecting a destination or an entry. */
typedef struct {
    enum { FETCH, CLAIM, FINISH } phase;
    u32 start,card[4],volume,size;
#ifdef MINI_CHAIN_TEST
    u32 second,log;
#endif
    u8 *code;
    u8 frame[512];
    u8 header[FW_HEADER];
} Bundle;
bool bundle_location(Bundle *,u32 start,const u32 card[4]);
bool bundle_header(Bundle *,const u8 *data);
bool bundle_expected(Bundle *,unsigned index,const u8 *data);
bool bundle_output(Bundle *,u8 *frame);
bool bundle_access(Bundle *,u8 *result);
#endif
