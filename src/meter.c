#include "meter.h"

/* Use both green sites of a 2x2 square. Meter the same 4:3 crop as the
 * viewfinder. Give the middle half twice the weight, and count highlights
 * across the whole picture. Never meter a film simulation or a date stamp. */
static Brightness measure(const u8 *frame) {
    unsigned sum=0,total=0;
    Brightness stats={0};
    for(unsigned y=8;y<720;y+=16) {
        const u8 *p=frame+y*1600+210;
        for(unsigned x=168;x<1120;x+=16,p+=20) {
            unsigned top=(p[1]>>2)|((p[2]&15)<<6);
            unsigned bottom=p[1600]|((p[1601]&3)<<8);
            unsigned level=(top+bottom+1)>>1;
            unsigned weight=1+(x>=400 && x<880 && y>=180 && y<540);
            sum+=weight*hm_brightness(level);
            total+=weight;
            stats.near_white+=level>=880;
            stats.clipped+=level>=956;
            ++stats.samples;
        }
    }
    stats.level=(sum+total/2)/total;
    return stats;
}
static unsigned clamp(unsigned v,unsigned lo,unsigned hi) {return v<lo?lo:v>hi?hi:v;}
bool timing_ok(SensorTiming t,Integration v) {
    return t.line_ns>=1000 && t.line_ns<=200000 && t.frame_rows<=8192 &&
        t.min_rows>=1 && t.margin>=1 && t.margin<t.frame_rows &&
        t.min_rows<=t.frame_rows-t.margin && t.max_gain16>=16 && t.max_gain16<=240 &&
        (t.mains_hz==0 || t.mains_hz==50 || t.mains_hz==60) &&
        v.gain16>=16 && v.gain16<=t.max_gain16 &&
        v.rows>=t.min_rows && v.rows<=t.frame_rows-t.margin;
}
static Integration allocate(SensorTiming t,unsigned target,unsigned current) {
    unsigned limit=t.frame_rows-t.margin;
    unsigned rows=clamp((target+8)>>4,t.min_rows,limit);
    if(t.mains_hz) {
        /* Use whole half-cycles when timing and gain range allow it.
         * Derive from the full period to avoid cumulative rounding errors. */
        unsigned half=500000000u/t.mains_hz;
        unsigned n=(rows*t.line_ns+t.line_ns/2)/half;
        if(n) {
            unsigned aligned=(n*half+t.line_ns/2)/t.line_ns;
            if(aligned>=t.min_rows && aligned<=limit && aligned*t.max_gain16>=target)
                rows=aligned;
        }
    }
    unsigned gain=clamp((target+rows/2)/rows,16,t.max_gain16);
    /* The requested amount is bounded, but rounding either integer
     * upward or downward can cross the stop boundary by half a step. */
    if(rows*gain>2*current) {
        if(gain>16) --gain;
        else --rows;
    } else if(2*rows*gain<current) {
        if(gain<t.max_gain16 && (rows==limit || ((target+8)>>4)>rows)) ++gain;
        else ++rows;
    }
    return (Integration){rows,gain};
}
bool meter_scene(Meter *m,const u8 *frame,unsigned size,SensorTiming t,
                 Integration actual,ReadingPlan *result) {
    if(!m || !frame || !result || size!=SENSOR_BYTES || !timing_ok(t,actual)) return false;
    Brightness s=measure(frame);
    unsigned current=actual.rows*actual.gain16;
    unsigned maxrows=t.frame_rows-t.margin;
    unsigned factor=256;
    /* Measure after the shared tone curve. Correct gradually in linear
     * exposure space. Cap either direction at one stop per settled frame. */
    /* A small light source can remain clipped even at minimum exposure.
     * Bias the target by up to four levels. Keep the two stable bands
     * overlapping when a highlight crosses the clipping threshold. */
    unsigned loss=clamp(s.clipped*200u/s.samples,0,4);
    unsigned aim=120-loss;
    if(s.level+7<aim || s.level>aim+7)
        factor=clamp(aim*256u/(s.level?s.level:1),128,512);
    if(s.near_white*10>s.samples && factor>320) factor=320;
    unsigned target=clamp((current*factor+128)>>8,16*t.min_rows,maxrows*t.max_gain16);
    Integration next=factor==256?actual:allocate(t,target,current);
    /* A white wall, a light source, or a single dark frame must not decide
     * Auto flash. Infer limited light from the sensitivity already needed. */
    bool dark=(current>=maxrows*64u || (current>=maxrows*32u && s.level<64)) && s.level<142;
    bool light=current<maxrows*48u || s.level>157;
    m->dark_count=dark?clamp(m->dark_count+1,0,3):0;
    m->light_count=light&&!dark?clamp(m->light_count+1,0,3):0;
    if(m->dark_count>=3) m->use_flash=true;
    if(m->light_count>=3) m->use_flash=false;
    *result=(ReadingPlan){next,s,m->use_flash,next.rows!=actual.rows||next.gain16!=actual.gain16};
    return true;
}
bool exposure_registers(SensorKind kind,SensorTiming t,Integration value,
                        int page,ExposurePlan *out) {
    if(!out) return false;
    *out=(ExposurePlan){0};
    if(!timing_ok(t,value)) return false;
    unsigned rows=value.rows,gain=value.gain16;
    if(kind==SUPERPIX_140A && page==1 && rows>=4 && t.margin>=4) {
        *out=(ExposurePlan){SP_ADDR,8,4,{{3,rows>>8},{4,rows},{0x24,gain},{1,1}}};
        return true;
    }
    if(kind==OMNIVISION_9732 && page==-1 && rows<=4095 && t.margin>=4) {
        *out=(ExposurePlan){OV_ADDR,16,4,{{0x3501,rows>>4},{0x3502,rows<<4},
                                         {0x350a,gain>>8},{0x350b,gain}}};
        return true;
    }
    return false;
}
