#ifndef HM_TEST_BINDING_H
#define HM_TEST_BINDING_H
/* In the loader's scratch page, 256 bytes before the signed header.
 * Each child startup must rediscover the same card and log allocation. */
enum { BINDING_ADDR=0x12fe00, BINDING_ID=0x31424d48, FIRST_BLOCK=8192,
       DATA_BLOCK=24576, TEST_SECTORS=61071360 };
typedef struct {
    u32 tag,card[4],serial,log,check;
} Binding;
_Static_assert(sizeof(Binding)<=256,"Loader note overlaps signed header");
#endif
