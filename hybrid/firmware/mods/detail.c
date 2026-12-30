/*
 * High-detail development on v008. Keep the factory allocation and ownership intact.
 * Send a separate GP420 frame through the existing scaler, with its normal output
 * dimensions and completion callback. Fall back to the original 800 source.
 */
#include "mods.h"

#if FW_ID_WORD == 0x000DA8E5u
enum { WIDTH=960, HEIGHT=720, LENGTH=WIDTH*HEIGHT*3/2 };
#define GEOMETRY ((volatile u32 *)0x14ac30)
#define SCALE ((int (*)(const u32 *))0x6beec)
static void *allocation;
static u8 *frame;
static int enabled,used;
static u32 original;

static int scale(u32 *geometry){
    if(!original || geometry!=(u32 *)GEOMETRY)return SCALE(geometry);
    /* 0x6beec copies exactly 9 words into private storage on entry. */
    u32 tmp[9];
    for(int i=0;i<9;i++)tmp[i]=geometry[i];
    geometry[0]=800;geometry[1]=600;geometry[4]=original;
    original=0;
    ((int(*)(void *,u32))0x32808)(frame,LENGTH);
    ((void(*)(void))0x32610)();
    used=1;
    return SCALE(tmp);
}

void detail_install(void){
    if(RAM32(0x6ee30)!=0x14ac2c ||
       RAM32(0x6e120)!=0xe2840004 || RAM32(0x6befc)!=0xe3a02024)return;
    /* This is a tail branch. Preserve the caller's link register. */
    enabled=patch32(0x6e128,0xeafff76f,branch(0x6e128,(u32)scale)&~0x01000000u);
}
int detail_requested(void){
    return state.detail && enabled && !allocation && (active==0 || active>=12);
}
u8 *detail_buffer(u8 *native){
    if(!detail_requested() || !busy ||
       GEOMETRY[0]!=800 || GEOMETRY[1]!=600 || GEOMETRY[2]!=1440 ||
       GEOMETRY[3]!=1080 || GEOMETRY[4]!=(u32)native ||
       GEOMETRY[7]!=0x22 || GEOMETRY[8]!=0x6db18 || !raw_headroom(LENGTH+0x20000))return 0;
    allocation=fw_malloc(LENGTH+32);
    if(!allocation)return 0;
    u32 address=((u32)allocation+31)&~31u;
    if(address<0x1a0000 || address>0x800000-LENGTH){
        HEAP_FREE(allocation);allocation=0;return 0;
    }
    frame=(u8 *)address;
    if(!raw_develop(frame,WIDTH,HEIGHT)){
        HEAP_FREE(allocation);allocation=0;return 0;
    }
    original=(u32)native;
    GEOMETRY[0]=WIDTH;GEOMETRY[1]=HEIGHT;GEOMETRY[4]=(u32)frame;
    return frame;
}
void detail_release(u32 status){
    if(!allocation)return;
    /* An uncertain hardware completion must not return live memory to the pool. */
    if(!status && used && !original)HEAP_FREE(allocation);
    else enabled=0;
    allocation=0;original=0;frame=0;used=0;
}
#else
void detail_install(void){}
int detail_requested(void){return 0;}
u8 *detail_buffer(u8 *native){(void)native;return 0;}
void detail_release(u32 status){(void)status;}
#endif
