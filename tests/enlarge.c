#include "media.h"
#include "enlarge.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static VideoFrame image;
static Enlargement work;
static u8 input[960*720*3/2],reference[5*1024*1024];
static unsigned boundary;
static bool collect(void *ctx,const void *p,u32 n) {
    (void)ctx;
    assert(n<=sizeof reference-boundary);
    memcpy(reference+boundary,p,n);
    boundary+=n;
    return true;
}
static bool verify(void *ctx,const void *p,u32 n) {
    u32 *index=ctx;
    assert(n<=boundary-*index && !memcmp(reference+*index,p,n));
    *index+=n;
    return true;
}
int main(void) {
    assert(!enlarge_still(&image,959,&work) && !enlarge_still(&image,0,&work));
    assert(!enlarge_still(NULL,800,&work) && !enlarge_still(&image,960,NULL));
    for(unsigned w=800;w<=960;w+=160) {
        unsigned h=w*3/4;
        u32 seed=11;
        for(unsigned i=0;i<w*h*3/2;i++) {
            seed=1664525u*seed+1013904223u;
            input[i]=seed>>24;
        }
        memset(&image,0xc3,sizeof image);
        memcpy(image.plane,input,w*h*3/2);
        boundary=0;
        assert(write_jpeg((Stream){NULL,collect,NULL,NULL},NULL,input,w,h,PRINT_W,PRINT_H));
        assert(enlarge_still(&image,w,&work));
        for(unsigned j=PRINT_W*PRINT_H*3/2;j<sizeof image;j++) assert(((u8*)&image)[j]==0xc3);
        u32 count=0;
        assert(write_jpeg((Stream){&count,verify,NULL,NULL},NULL,image.plane,PRINT_W,PRINT_H,PRINT_W,PRINT_H));
        assert(count==boundary && count>10000);
        printf("PASS  %u x %u to 1440 x 1080 in place, all %u JPEG bytes match, guards intact\n",w,h,count);
    }
}
