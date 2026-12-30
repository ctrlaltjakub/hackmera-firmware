#ifndef BLOCK_IMAGE_H
#define BLOCK_IMAGE_H
#include "storage.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
typedef struct {
    FILE *disk;
    bool present,fail_flush;
    int writes,fail_at;
    u32 count;
} TestCard;
static bool image_present(void *ctx) { return ((TestCard *)ctx)->present; }
static bool image_read(void *ctx,u32 pos,void *buffer,u32 n) {
    TestCard *d=ctx;
    assert(pos<d->count && n<=d->count-pos);
    return !fseek(d->disk,(long)pos*512,SEEK_SET) && fread(buffer,512,n,d->disk)==n;
}
static bool image_write(void *ctx,u32 pos,const void *buffer,u32 n) {
    TestCard *d=ctx;
    assert(pos<d->count && n<=d->count-pos);
    if(++d->writes==d->fail_at) return false;
    return !fseek(d->disk,(long)pos*512,SEEK_SET) && fwrite(buffer,512,n,d->disk)==n;
}
static bool image_sync(void *ctx) {
    TestCard *d=ctx;
    return !d->fail_flush && !fflush(d->disk);
}
static Blocks make_image(TestCard *d,const char *name,u32 sectors) {
    *d=(TestCard){.present=true,.count=sectors,.disk=fopen(name,"w+b")};
    assert(d->disk && image_write(d,sectors-1,(u8[512]){0},1));
    return (Blocks){d,sectors,image_present,image_read,image_write,image_sync};
}
#endif
