#include "media.h"

/* Standalone baseline sequential JPEG writer. Streams 16x16 MCUs so that
 * a 1440x1080 export never needs a full-size intermediate framebuffer. */
typedef struct {
    Stream file;
    u8 sector[1024],quant[64],ac_bits[256];
    u16 ac[256];
    int prev[3];
    u32 hold;
    unsigned position,held;
    bool ok;
} Jpeg;
static const u8 zig[64]={
    0,1,8,16,9,2,3,10,17,24,32,25,18,11,4,5,12,19,26,33,40,48,41,34,27,20,13,6,
    7,14,21,28,35,42,49,56,57,50,43,36,29,22,15,23,30,37,44,51,58,59,52,45,38,31,
    39,46,53,60,61,54,47,55,62,63
};
static void flush(Jpeg *j) {
    if(j->ok && j->position) j->ok=j->file.write(j->file.context,j->sector,j->position);
    j->position=0;
}
static void put(Jpeg *j,u8 v) {
    j->sector[j->position++]=v;
    if(j->position==sizeof j->sector) flush(j);
}
static void word(Jpeg *j,u16 v) { put(j,v>>8); put(j,v); }
static void bits(Jpeg *j,unsigned value,unsigned count) {
    j->hold=(j->hold<<count) | (value&((1u<<count)-1));
    j->held+=count;
    while(j->held>=8) {
        j->held-=8;
        u8 v=j->hold>>j->held;
        put(j,v);
        if(v==255) put(j,0);
    }
}
static void ac_symbol(Jpeg *j,unsigned symbol,unsigned code,unsigned n) {
    j->ac[symbol]=code;
    j->ac_bits[symbol]=n;
    put(j,symbol);
}
static void huffman(Jpeg *j) {
    word(j,0xffc4); word(j,2+17+12+17+162);
    put(j,0);
    for(int i=1;i<=16;i++) put(j,i==4?12:0);
    for(int i=0;i<12;i++) put(j,i);
    put(j,16);
    for(int i=1;i<=16;i++) put(j,i==2?2:i==3?1:i==4?2:i==10?157:0);
    ac_symbol(j,0,0,2); ac_symbol(j,1,1,2); ac_symbol(j,2,4,3);
    ac_symbol(j,3,10,4); ac_symbol(j,17,11,4);
    unsigned code=768;
    ac_symbol(j,240,code++,10);
    for(int r=0;r<16;r++) for(int size=1;size<=10;size++) {
        unsigned index=r*16+size;
        if(!j->ac_bits[index]) ac_symbol(j,index,code++,10);
    }
}
static void emit(Jpeg *j,unsigned symbol) {
    bits(j,j->ac[symbol],j->ac_bits[symbol]);
}
static void coefficient(Jpeg *j,int run,int v) {
    unsigned magnitude=v<0?-v:v,size=0;
    for(unsigned t=magnitude;t;t>>=1) size++;
    if(run<0) bits(j,size,4);
    else emit(j,(unsigned)run*16+size);
    if(size) bits(j,v<0?v-1:v,size);
}
static const int8_t basis[8][8]={
    {91,91,91,91,91,91,91,91},
    {126,106,71,25,-25,-71,-106,-126},
    {118,49,-49,-118,-118,-49,49,118},
    {106,-25,-126,-71,71,126,25,-106},
    {91,-91,-91,91,91,-91,-91,91},
    {71,-126,25,106,-106,-25,126,-71},
    {49,-118,118,-49,-49,118,-118,49},
    {25,-71,106,-126,126,-106,71,-25}
};
static void encode_block(Jpeg *j,int channel,const u8 *block) {
    int tmp[64],dct[64];
    for(int y=0;y<8;y++) for(int u=0;u<8;u++) {
        int acc=0;
        for(int x=0;x<8;x++) acc+=basis[u][x]*(block[8*y+x]-128);
        tmp[y*8+u]=acc;
    }
    for(int v=0;v<8;v++) for(int u=0;u<8;u++) {
        int acc=0,i=v*8+u;
        for(int y=0;y<8;y++) acc+=basis[v][y]*tmp[8*y+u];
        int step=j->quant[i]<<16;
        dct[i]=(acc+(acc>=0?step/2:-step/2))/step;
    }
    coefficient(j,-1,dct[0]-j->prev[channel]);
    j->prev[channel]=dct[0];
    int run=0;
    for(int i=1;i<64;i++) {
        int v=dct[zig[i]];
        if(!v) { run++; continue; }
        while(run>=16) { emit(j,240); run-=16; }
        coefficient(j,run,v);
        run=0;
    }
    if(run) emit(j,0);
}
static int row(int y,int width,int c) { return c?(3*y+1)*width+c-1:(3*(y>>1)+2*(y&1))*width; }
typedef struct { int a,b; unsigned f; } Axis;
static Axis map(int i,int length,int target) {
    int coord=limit((((i<<1)+1)*length*128)/target-128,0,(length-1)*256);
    int base=coord>>8;
    return (Axis){base,base+(base+1<length),coord&255};
}
static void mcu(Jpeg *j,const u8 *gp,int w,int h,int dw,int dh,int left,int top) {
    u8 block[64];
    for(int n=0;n<6;n++) {
        int c=n<4?0:n-3;
        int sub=c!=0;
        int x0=c?left/2:left+8*(n%2),y0=c?top/2:top+8*(n/2);
        Axis hor[8];
        for(int x=0;x<8;x++) hor[x]=map(x0+x,w>>sub,dw>>sub);
        for(int y=0;y<8;y++) {
            Axis ver=map(y0+y,h>>sub,dh>>sub);
            const u8 *a=gp+row(ver.a,w,c),*b=gp+row(ver.b,w,c);
            for(int x=0;x<8;x++) {
                int l=hor[x].a<<sub,r=hor[x].b<<sub;
                unsigned f=hor[x].f;
                unsigned p=a[l]*(256-f)+a[r]*f,q=b[l]*(256-f)+b[r]*f;
                block[y*8+x]=(p*(256-ver.f)+q*ver.f+32768)>>16;
            }
        }
        encode_block(j,c,block);
    }
}
bool write_jpeg_scaled(Stream out,const Shot *shot,const u8 *gp,int w,int h,int dw,int dh,unsigned scale) {
    if(!scale || scale>64) return false;
    if(!gp || !out.write || w<2 || h<2 || dw<2 || dh<2 || ((w|h|dw|dh)&1) ||
       w>1440 || h>1080 || dw>1440 || dh>1080) return false;
    Jpeg j={.file=out,.ok=true};
    word(&j,0xffd8);
    if(shot) {
        u8 exif[JPEG_EXIF];
        unsigned count=write_exif(exif,shot);
        word(&j,0xffe1); word(&j,2+count);
        for(unsigned i=0;i<count;i++) put(&j,exif[i]);
    }
    word(&j,0xffdb); word(&j,67); put(&j,0);
    for(int i=0;i<64;i++) {
        int k=zig[i],x=k%8,y=k/8;
        j.quant[k]=limit(scale*(5+(x*x+y*y+2)/3),1,255);
        put(&j,j.quant[k]);
    }
    word(&j,0xffc0); word(&j,17);
    put(&j,8); word(&j,dh); word(&j,dw); put(&j,3);
    for(int c=1;c<=3;c++) { put(&j,c); put(&j,c==1?0x22:0x11); put(&j,0); }
    huffman(&j);
    word(&j,0xffda); word(&j,12); put(&j,3);
    for(int c=1;c<=3;c++) { put(&j,c); put(&j,0); }
    put(&j,0); put(&j,63); put(&j,0);
    for(int y=0;y<dh && j.ok;y+=16) for(int x=0;x<dw && j.ok;x+=16) mcu(&j,gp,w,h,dw,dh,x,y);
    if(j.held) bits(&j,255,8-j.held);
    word(&j,0xffd9);
    flush(&j);
    return j.ok;
}
bool write_jpeg(Stream out,const Shot *shot,const u8 *gp,int w,int h,int dw,int dh) {
    return write_jpeg_scaled(out,shot,gp,w,h,dw,dh,1);
}
