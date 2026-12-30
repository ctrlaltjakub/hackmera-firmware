/* No storage commands, direct register requests, code uploads, camera input
 * or sensor writes. All operations have bounded work and use a fixed reply. */
#include "live.h"
#include "gp_inputs.h"
#include "meter.h"

static u32 sample(u32 address) {
    return *(const volatile u32 *)(uintptr_t)address;
}
bool lab_open(Lab *lab,const u8 ticket[8],u32 tick) {
    if(!lab || !ticket) return false;
    clear(lab,sizeof *lab);
    bytes(lab->ticket,ticket,8);
    lab->start=tick;
    lab->enabled=(lab->ticket[0]|lab->ticket[1])!=0;
    return lab->enabled;
}
static void pins(u8 *out,unsigned bank) {
    u32 base=0xc0000000+32*bank;
    GpInputs input=gp_inputs();
    store32(out,input.buttons);
    store32(out+4,input.external_power);
    for(unsigned k=0;k<5;k++) store32(out+8+4*k,sample(base+4*k));
}
static void plan(u8 *out,unsigned value) {
    bool sp=(value&0x8000)==0;
    unsigned rows=value&1023,gain=16+((value>>10)&31)*4;
    ExposurePlan result;
    /* Calculation only. No sensor is addressed. */
    bool valid=exposure_registers(sp?SUPERPIX_140A:OMNIVISION_9732,
        (SensorTiming){41667,800,4,8,128,50},(Integration){rows,gain},sp?1:-1,&result);
    if(!valid) return;
    out[0]=result.address;
    out[1]=result.bits;
    out[2]=result.count;
    for(unsigned i=0;i<result.count;i++) {
        store16(out+4+4*i,result.sequence[i].reg);
        out[6+4*i]=result.sequence[i].value;
    }
}
bool lab_request(Lab *l,const u8 setup[8],u32 tick) {
    if(!l || !setup || !l->enabled) return false;
    if(tick-l->start>=LAB_LIFETIME || l->sequence==0xffffffffu) {
        l->enabled=false;
        return false;
    }
    unsigned arg=read16(setup+2),op=setup[1];
    if(setup[0]!=0xc0 || read16(setup+4)!=LAB_TAG || read16(setup+6)!=LAB_BYTES ||
       op<LAB_PING || op>LAB_PIXELS || (op==LAB_KEYS && arg>3) ||
       (op==LAB_SOUND && (arg>>12)>4)) return false;
    if((op==LAB_RENDER && (!l->replay.started || arg)) ||
       (op==LAB_PIXELS && (!l->rendered || arg>=sizeof l->screen/32))) return false;
    u8 *p=l->reply,*data=p+24;
    clear(p,LAB_BYTES);
    if(op>=LAB_SCENE && op<=LAB_RESULT) {
        if(!replay_step(&l->replay,op,arg,data)) return false;
        l->rendered=false;
    }
    bytes(p,"HMLB",4);
    p[4]=1;
    p[5]=op;
    store16(p+6,arg);
    bytes(p+8,l->ticket,8);
    store32(p+16,++l->sequence);
    store32(p+20,tick);
    switch(op) {
        case LAB_PING:
            bytes(data,"Hackmera Lab",12);
            bytes(data+20,"KEY1LCD1",8);
            store32(data+16,LAB_LIFETIME-(tick-l->start));
            break;
        case LAB_POWER: {
            static const u8 regs[]={8,12,16,20,40,92,100,104};
            for(unsigned k=0;k<sizeof regs;k++)
                store32(data+4*k,sample(0xd0000000+regs[k]));
            break;
        }
        case LAB_KEYS: pins(data,arg); break;
        case LAB_DISPLAY:
            store32(data,sample(0xc0090000));
            store32(data+4,sample(0xc0090004));
            store32(data+8,sample(0xc0090014));
            store32(data+12,sample(0xc0000030));
            store32(data+16,sample(0xc0000070));
            break;
        case LAB_TIMING:
            store32(data,sample(0xc0020060));
            store32(data+4,sample(0xc0020070));
            store32(data+8,sample(0xc00d0000));
            store32(data+12,sample(0xc00d0004));
            store32(data+16,sample(0xc00d0018));
            store32(data+20,sample(0xc0250018));
            break;
        case LAB_TONE:
            for(unsigned i=0;i<32;i++) data[i]=hm_brightness(arg+i);
            break;
        case LAB_SOUND: {
            /* Render a short slice in RAM without touching the speaker. */
            int16_t pcm[16]={0};
            sfx(arg>>12,arg&4095,pcm,16);
            bytes(data,pcm,32);
            break;
        }
        case LAB_SHUTTER: plan(data,arg); break;
        case LAB_RENDER:
            /* Only isolated state and a blank background are drawn. Never
             * read the real framebuffer, the sensor or the display port. */
            draw(&l->replay.camera,l->screen,NULL);
            l->rendered=true;
            bytes(data,"LCD1",4);
            store16(data+4,LCD_W);
            store16(data+6,LCD_H);
            store32(data+8,l->replay.ms);
            break;
        case LAB_PIXELS:
            bytes(data,l->screen+16*arg,32);
            break;
        case LAB_END: l->enabled=false; break;
    }
    store32(p+56,fingerprint(p,56));
    return true;
}
