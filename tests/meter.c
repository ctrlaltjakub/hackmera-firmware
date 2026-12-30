/* Image parity, exposure convergence and preview cost. No pictures needed
 * in the repository. Optionally pipe a local packed frame on stdin. */
#include "meter.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static u8 raw[SENSOR_BYTES],full[960*720*3/2],gp[PREVIEW_SIZE];
static u16 view[LCD_H*VIEW_W];
static Scratch scratch;
static SensorTiming timing={41667,800,4,8,128,50};
static void set4(u8 *p,unsigned a,unsigned b,unsigned c,unsigned d) {
    p[0]=a;p[1]=(a>>8)|(b<<2);p[2]=(b>>6)|(c<<4);
    p[3]=(c>>4)|(d<<6);p[4]=d>>2;
}
static void flat(unsigned level) {
    set4(raw,level,level,level,level);
    for(unsigned i=5;i<SENSOR_BYTES;i+=5) memcpy(raw+i,raw,5);
}
static unsigned luma(u8 *source,unsigned w,unsigned x,unsigned y) {
    return source[(y/2)*3*w+(y&1)*2*w+x];
}
/* Compare quantized LCD colours to area-averaged full development. */
static unsigned difference(int l,int u,int v,u16 pix) {
    u-=128;v-=128;
    int r=limit(l+((359*v+128)>>8),0,255)>>3;
    int g=limit(l-((88*u+183*v+128)>>8),0,255)>>2;
    int b=limit(l+((454*u+128)>>8),0,255)>>3;
    return 8*abs(r-(pix>>11))+4*abs(g-((pix>>5)&63))+8*abs(b-(pix&31));
}
static void simulation_errors(bool synthetic) {
    static Settings s;
    settings_init(&s);
    s.active=300;s.count=1;
    Film *film=s.films;
    film->id=300;
    for(int k=0;k<3;k++) {
        if(!k) {
            /* The example included with the phone. */
            film->look=(Look){.contrast=24,.shadows=-6,.highlights=-9,.saturation=-100,
                              .grain=22,.size=2,.vignette=9};
            film->extra=(Extra){.sharp=-12,.denoise=21,.toe=14,.shoulder=22};
        } else if(k==1) {
            film->look=(Look){.contrast=12,.saturation=10,.warmth=4,.grain=30,.size=3,.vignette=12};
            film->extra=(Extra){.mid=-3,.exposure=1,.sharp=5,.clarity=2,.texture=4,
                .vibrance=12,.shadow_hue=4,.shadow_tone=14,.light_hue=16,.light_tone=5,
                .mix={{3,10,5},{2,-5,4},{-6,-4,10},{1,15,-9},{3,6,8},{7,20,-7},{5,-12,7},{2,-3,0}}};
        } else {
            film->look=(Look){.saturation=-100,.grain=30,.size=2,.contrast=12,.vignette=8};
            film->extra=(Extra){.toe=4,.sharp=5,.exposure=-3,.clarity=2,.texture=4};
        }
        assert(hm_raw(raw,full,960,&scratch) && hm_grade(full,960,720,&film->look,&film->extra));
        printf("Simulation %d, mean LCD RGB error",k);
        for(int sample=0;sample<=2;sample++) {
            assert(raw_preview(raw,sizeof raw,gp,&scratch,sample) && compose_preview(&s,gp,view,&scratch));
            unsigned sum=0;
            for(int y=0;y<LCD_H;y++) for(int x=0;x<VIEW_W;x++) {
                int l=0,u=0,v=0,n=0;
                for(int j=y*720/LCD_H;j<(y+1)*720/LCD_H;j++)
                    for(int i=x*960/VIEW_W;i<(x+1)*960/VIEW_W;i++) {
                        l+=luma(full,960,i,j);
                        int t=((j/2)*3+1)*960+(i&~1);
                        u+=full[t];v+=full[t+1];n++;
                    }
                sum+=difference((l+n/2)/n,(u+n/2)/n,(v+n/2)/n,view[y*VIEW_W+x]);
            }
            /* Synthetic stripes exercise aliasing, grain and saturated edges.
             * Thresholds apply only to that fixed fixture. */
            static const unsigned limit[3][3]={{13,6,5},{23,9,7},{11,5,4}};
            if(synthetic) assert(sum<limit[k][sample]*VIEW_W*LCD_H*3);
            printf(" %.2f",(double)sum/(VIEW_W*LCD_H*3));
        }
        puts("");
    }
    assert(!compose_preview(&s,gp,view,NULL));
    film->look.size=0;
    assert(!compose_preview(&s,gp,view,&scratch));
    film->look.size=5;
    assert(!compose_preview(&s,gp,view,&scratch));
    film->look.size=4;
    film->look.saturation=100;
    for(unsigned i=0;i<PREVIEW_SIZE;i++) gp[i]=((i>>1)^(i>>3))&1?0:255;
    assert(compose_preview(&s,gp,view,&scratch));
}

static void errors(bool synthetic) {
    u32 before=fingerprint(raw,SENSOR_BYTES);
    assert(hm_raw(raw,full,960,&scratch));
    Meter m={0};
    ReadingPlan plan;
    assert(meter_scene(&m,raw,sizeof raw,timing,(Integration){240,16},&plan));
    printf("Meter %u/255, %u near white, %u clipped of %u. ",plan.stats.level,plan.stats.near_white,
           plan.stats.clipped,plan.stats.samples);
    for(Sampling s=QUICK_VIEW;s<=FINE_VIEW;s++) {
        assert(raw_preview(raw,sizeof raw,gp,&scratch,s));
        assert(compose_preview(NULL,gp,view,&scratch));
        unsigned yerr=0,uv=0;
        for(int y=0;y<LCD_H;y++) for(int x=0;x<VIEW_W;x++) {
            int sum=0,u=0,v=0,n=0;
            for(int j=y*720/LCD_H;j<(y+1)*720/LCD_H;j++) {
                for(int i=x*960/VIEW_W;i<(x+1)*960/VIEW_W;i++) {
                    sum+=luma(full,960,i,j);
                    int k=((j/2)*3+1)*960+(i&~1);
                    u+=full[k];v+=full[k+1];n++;
                }
            }
            int a=(2*x+1)*PREVIEW_W/(2*VIEW_W),b=(2*y+1)*PREVIEW_H/(2*LCD_H);
            int tile=(b/2)*3*PREVIEW_W+(a&~1);
            int k=tile+PREVIEW_W;
            int value=(gp[tile]+gp[tile+1]+gp[tile+2*PREVIEW_W]+gp[tile+2*PREVIEW_W+1]+2)>>2;
            yerr+=abs((sum+n/2)/n-value);
            uv+=abs((u+n/2)/n-gp[k])+abs((v+n/2)/n-gp[k+1]);
        }
        printf("%u Y/UV %.2f/%.2f ",s,(double)yerr/(VIEW_W*LCD_H),(double)uv/(VIEW_W*LCD_H*2));
        if(s==FINE_VIEW) assert(yerr<14*VIEW_W*LCD_H && uv<12*VIEW_W*LCD_H*2);
    }
    puts("");
    simulation_errors(synthetic);
    assert(before==fingerprint(raw,SENSOR_BYTES));
}
static void frames(void) {
    for(unsigned y=0;y<720;y++) for(unsigned x=0;x<1280;x+=4) {
        u8 *p=raw+1600*y+5*x/4;
        unsigned l=(x/5+y*2+((x/8+y/8)%2)*89)%450;
        unsigned blue=(x+y)%400,green=(l+((x+y)%16)*4);
        if(y&1) set4(p,green,l,green,l);
        else set4(p,blue,green,blue,green);
    }
    errors(true);
    for(unsigned l=0;l<=1023;l+=31) {
        flat(l);
        unsigned gray=hm_brightness(l);
        for(unsigned s=0;s<3;s++) {
            assert(raw_preview(raw,SENSOR_BYTES,gp,&scratch,s));
            for(unsigned i=0;i<PREVIEW_SIZE;i++)
                assert(gp[i]==((i/PREVIEW_W)%3==1?128:gray));
        }
    }
    assert(!raw_preview(raw,SENSOR_BYTES-1,gp,&scratch,QUICK_VIEW));
    assert(!raw_preview(raw,SENSOR_BYTES,gp,&scratch,7));
    assert(!raw_preview(raw,SENSOR_BYTES,gp,NULL,QUICK_VIEW));
}
static unsigned amount(Integration v) { return v.rows*v.gain16; }
static void mixed_light(void) {
    Meter m={0};
    ReadingPlan p;
    for(unsigned rows=0;rows<=176;rows+=16) {
        Integration v={240,16};
        for(unsigned n=0;n<40;n++) {
            /* Dim subject, bright sky or a light source above it. The top
             * edge stays saturated even at the shortest exposure. */
            unsigned l=12*amount(v)/1024;
            flat(l<956?l:956);
            memset(raw,255,rows*1600);
            assert(meter_scene(&m,raw,sizeof raw,timing,v,&p));
            assert(timing_ok(timing,p.next));
            if(!p.change) break;
            v=p.next;
        }
        assert(!p.change && p.stats.level>=102 && p.stats.level<=128);
        assert(hm_brightness(12*amount(v)/1024)>=70);
    }
    for(unsigned level=0;level<=1023;level+=341) {
        flat(level);
        for(unsigned rows=4;rows<=792;rows++) for(unsigned gain=16;gain<=128;gain+=16) {
            Integration actual={rows,gain};
            assert(meter_scene(&m,raw,sizeof raw,timing,actual,&p));
            assert(timing_ok(timing,p.next));
            assert(amount(p.next)*2>=amount(actual) && amount(p.next)<=2*amount(actual));
        }
    }
}
static void exposures(void) {
    ExposurePlan list;
    Integration v={509,40};
    assert(exposure_registers(SUPERPIX_140A,timing,v,1,&list));
    assert(list.bits==8 && list.count==4 && list.address==SP_ADDR);
    assert(list.sequence[0].value==1 && list.sequence[1].value==253 &&
           list.sequence[2].value==40 && list.sequence[3].value==1);
    assert(exposure_registers(OMNIVISION_9732,timing,v,-1,&list));
    assert(list.bits==16 && list.address==OV_ADDR && list.sequence[0].value==31 &&
           list.sequence[1].value==208 && list.sequence[3].value==40);
    assert(!exposure_registers(SUPERPIX_140A,timing,v,0,&list) && !list.count);
    assert(!exposure_registers(OMNIVISION_9732,timing,v,1,&list));
    assert(!exposure_registers(UNIDENTIFIED,timing,v,-1,&list));
    assert(!exposure_registers(SUPERPIX_140A,timing,(Integration){793,16},1,&list));
    assert(!timing_ok((SensorTiming){41667,800,4,8,128,67},v));
    assert(!timing_ok(timing,(Integration){4,0}));
    Meter meter={0}; ReadingPlan p;
    flat(0);
    for(unsigned n=0;n<3;n++) {
        assert(meter_scene(&meter,raw,SENSOR_BYTES,timing,(Integration){792,128},&p));
        assert(p.dark==(n==2) && !p.change);
    }
    flat(190);
    for(unsigned n=0;n<3;n++) {
        assert(meter_scene(&meter,raw,SENSOR_BYTES,timing,(Integration){240,16},&p));
        assert(p.dark==(n!=2) && !p.change && p.stats.samples==2700);
    }
    /* Black out both side bands outside the crop. Neither should meter. */
    for(unsigned y=0;y<720;y++) {
        memset(raw+y*1600,0,200);
        memset(raw+y*1600+1400,0,200);
    }
    assert(meter_scene(&meter,raw,sizeof raw,timing,v,&p) && p.stats.level==hm_brightness(190));
    for(unsigned y=0;y<60;y++) memset(raw+y*1600,255,1600);
    assert(meter_scene(&meter,raw,sizeof raw,timing,v,&p) && p.stats.clipped && p.change);
    assert(p.next.gain16*p.next.rows<v.gain16*v.rows);
    assert(!meter_scene(&meter,raw,SENSOR_BYTES-1,timing,v,&p));
    for(unsigned hz=0;hz<=60;hz+=10) {
        if(hz && hz<50) continue;
        SensorTiming t=timing;t.mains_hz=hz;
        for(unsigned scene=2;scene<=2048;scene*=2) {
            v=(Integration){scene>32?792:4,scene>32?128:16};
            for(unsigned frame=0;frame<32;frame++) {
                unsigned light=scene*v.gain16*v.rows/1024;
                flat(light<959?light:959);
                assert(meter_scene(&meter,raw,sizeof raw,t,v,&p));
                assert(timing_ok(t,p.next));
                if(!p.change) break;
                v=p.next;
            }
            if(p.change || p.stats.level<109 || p.stats.level>132)
                printf("Unstable %u Hz scene %u (%u x %u), luma %u\n",hz,scene,v.rows,v.gain16,p.stats.level);
            assert(!p.change && p.stats.level>=109 && p.stats.level<=132);
        }
    }
}
int main(int argc,char **argv) {
    if(argc==2 && !strcmp(argv[1],"--stdin")) {
        assert(fread(raw,1,sizeof raw,stdin)==sizeof raw && getchar()==EOF);
        errors(false);
        return 0;
    }
    exposures();
    mixed_light();
    frames();
    puts("PASS  RAW viewfinder, measured crop, clipping, flash hysteresis, exposure convergence, 50/60 Hz and sensor plans");
}
