#include "microphone.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

/* Reference input and expected output are evaluated at physical time. */
enum { N=48000,SPACE=N+256 };
static int16_t input[N],large[SPACE],small[SPACE];
static u32 seed=2371;
static unsigned size_for(unsigned n) { return (n*376u+374u)/375u; }
static unsigned run(unsigned n,bool variable,int16_t *out) {
    Microphone mic={0};
    unsigned consumed=0,total=0;
    while(consumed<n) {
        seed=1664525u*seed+1013904223u;
        unsigned request=variable?1+((seed>>16)%MIC_BLOCK):MIC_BLOCK;
        if(request>n-consumed) request=n-consumed;
        int16_t block[MIC_OUTPUT+1];
        block[MIC_OUTPUT]=12345;
        unsigned made=microphone_feed(&mic,input+consumed,request,block);
        assert(made<=MIC_OUTPUT && block[MIC_OUTPUT]==12345);
        assert(total+made<=SPACE);
        memcpy(out+total,block,made*2);
        total+=made;
        consumed+=request;
        assert(total==size_for(consumed>MIC_RADIUS?consumed-MIC_RADIUS:0));
    }
    unsigned tail=microphone_finish(&mic,out+total);
    assert(tail<=MIC_RADIUS+1 && !mic.started && !microphone_finish(&mic,out));
    assert(total+tail==size_for(n));
    return total+tail;
}
static void constant(void) {
    const int16_t edges[]={-32768,-1,0,1,32767};
    for(unsigned i=0;i<5;i++) {
        for(int j=0;j<N;j++) input[j]=edges[i];
        for(unsigned n=0;n<800;n++) {
            unsigned count=run(n,true,small);
            for(unsigned k=0;k<count;k++) assert(small[k]==edges[i]);
        }
    }
}
static void signal(unsigned frequency) {
    const double speed=144000000.0/(141*64),omega=frequency*6.283185307179586;
    for(int j=0;j<N;j++) input[j]=(int16_t)lround(26000*sin(j*omega/speed));
    unsigned n=run(N,true,small);
    double sum=0;
    for(unsigned i=32;i<n-32;i++) {
        double offset=small[i]-26000*sin(i*omega/16000);
        sum+=offset*offset;
    }
    double rms=sqrt(sum/(n-64));
    printf("Measured %.3f sample units RMS at %u Hz\n",rms,frequency);
    assert(rms<(frequency==6400?80:8));
}
int main(void) {
    constant();
    for(unsigned i=0;i<N;i++) {
        seed=1664525u*seed+1013904223u;
        input[i]=(i&7)==0?32767:(i&7)==1?-32768:(int16_t)(seed>>16);
    }
    unsigned n=run(N,false,large);
    assert(n==48128 && run(N,true,small)==n && !memcmp(large,small,n*2));
    for(unsigned k=0;k<n;k+=376) assert(small[k]==input[k/376*375]);
    signal(137);
    signal(3170);
    signal(5400);
    signal(6400);
    puts("PASS  exact microphone duration, all short clip tails, arbitrary packet splits, saturation and frequency response");
}
