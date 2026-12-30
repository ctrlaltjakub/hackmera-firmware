#include "camera.h"

/* Five original short mechanical and electronic cues. 16 kHz, mono signed PCM.
 * A sample is a pure function of cue and time, so buffering cannot change it. */
int sfx(int effect,u32 start,int16_t *out,int n) {
    static const u16 lengths[5]={2700,2350,2520,615,1760};
    if((unsigned)effect>=5 || start>=lengths[effect] || n<=0) return 0;
    unsigned length=lengths[effect];
    if(start+(unsigned)n>length) n=(int)(length-start);
    for(int i=0;i<n;i++) {
        unsigned t=start+i;
        int left=(int)(length-t);
        int gain=limit(t*5,0,256)*limit(left*300/(int)length,0,256)>>8;
        int sample;
        if(effect==SND_CAPTURE) {
            unsigned mix=(t+9u)*0x82a20b17u;
            mix=(mix^(mix>>14))*0x5d1f89c3u;
            int noise=(int)(mix>>24)-128;
            int age=t<1040?t:t-1040;
            sample=(noise*limit(256-age/3,0,256))/256;
            if(age<175) sample+=(age%29<14?22:-22);
        } else {
            unsigned speed=effect==SND_START?3400+t*2:
                effect==SND_STOP?7810-t*2:effect==SND_KEY?6000:4300;
            unsigned phase=(t*speed>>8)&255;
            sample=(phase<128?(int)phase:255-(int)phase)-64;
            if(effect==SND_ALERT && t>655 && t<915) sample=0;
        }
        out[i]=(int16_t)(sample*gain/2);
    }
    return n;
}
