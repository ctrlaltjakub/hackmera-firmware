#include "sd.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

typedef struct {
    u32 sectors,commands,programs,delay,busy,after,lanes,clock,offset,wrong,required;
    bool present,old,bytes,slow,readonly,four,wide,app,selected,block512,observed;
    u8 sector[512];
    SdResult inject;
} Mock;

static bool present(void *p) { return ((Mock *)p)->present; }
static bool wait_ms(void *p,unsigned n) { ((Mock *)p)->delay+=n; return true; }
static bool configure(void *p,u32 hz,unsigned lanes,bool startup) {
    Mock *m=p;
    if(startup) assert(hz<=400000 && lanes==1);
    else assert(m->selected && hz<=25000000 && (lanes==4)==m->wide);
    m->clock=hz; m->lanes=lanes;
    return true;
}
static SdResult send_cmd(void *p,SdCommand *q) {
    Mock *m=p;
    m->commands++;
    bool app=m->app;
    m->app=false;
    const u32 rca=0xcafe0000u;
    assert(app==(q->code==6 || q->code==41 || q->code==51));
    if(q->code==m->required && m->inject) return m->inject;
    switch(q->code) {
        case 0:
            assert(!q->argument && q->reply==NO_ACK);
            break;
        case 8:
            assert(q->argument==0x1aa && q->reply==ACK_ECHO);
            q->words[0]=m->wrong==8?0x2aa:0x1aa;
            if(m->old) return SD_NOREPLY;
            break;
        case 55:
            assert(q->argument==(m->selected?rca:0));
            m->app=true;
            q->words[0]=m->wrong==55?0:32;
            break;
        case 41:
            assert(q->reply==ACK_POWER && !!(q->argument&(1u<<30))==!m->old);
            q->words[0]=m->wrong==41?0:0xff8000;
            if(m->delay>=m->after) q->words[0]|=m->bytes?0x80000000u:0xc0000000u;
            break;
        case 2:
            q->words[0]=0x12345678;
            break;
        case 3:
            q->words[0]=m->wrong==3?0:rca;
            break;
        case 9:
            assert(q->argument==rca && q->reply==ACK_LONG);
            q->words[0]=m->slow?0x0a:0x32;
            if(m->bytes) {
                /* C_SIZE=4095, MULT=7, 512 or 1024 byte maximum block. */
                q->words[1]=(m->sectors==4194304u?10u:9u)<<16 | 1023u;
                q->words[2]=0xc0038000u;
            } else {
                u32 k=m->sectors/1024u-1;
                q->words[0]|=1u<<30;
                q->words[1]=(9u<<16)|(k>>16);
                q->words[2]=k<<16;
            }
            if(m->observed) {
                /* CSD only, no serial number. Recorded during a passive
                 * check on the owner's working 32 GB card. */
                const u32 active[4]={0x400e005a,0x5b590000,0xe8f77f80,0x0a4000ef};
                memcpy(q->words,active,sizeof active);
            }
            if(m->readonly) q->words[3]|=1u<<12;
            if(m->wrong==9) q->words[0]^=1u<<30;
            break;
        case 7:
            assert(q->argument==rca && q->reply==ACK_BUSY);
            m->selected=true;
            break;
        case 13:
            assert(m->selected && q->argument==rca);
            if(m->busy) { q->words[0]=7<<9; m->busy--; }
            else q->words[0]=(4<<9)|0x100;
            if(m->wrong==13) q->words[0]|=1u<<25;
            break;
        case 16:
            assert(m->bytes && q->argument==512);
            m->block512=true;
            break;
        case 51:
            assert(q->read && q->bytes==8);
            q->read[1]=m->four?5:1;
            break;
        case 6:
            assert(q->argument==2 && m->four);
            m->wide=true;
            break;
        case 17:
        case 24:
            assert(m->selected && (!m->bytes || m->block512));
            assert(q->bytes==512 && q->argument==m->offset);
            if(q->code==24) {
                assert(!m->readonly && q->write);
                memcpy(m->sector,q->write,512); m->programs++; m->busy=3;
            } else memcpy(q->read,m->sector,512);
            if(m->wrong==17) m->present=false;
            break;
        default: assert(false);
    }
    return SD_OK;
}
static SdBus bus(Mock *m) {
    return (SdBus){m,present,configure,wait_ms,send_cmd,4,24000000};
}
static Mock device(unsigned gb) {
    return (Mock){.sectors=gb*2097152u,.present=true,.bytes=gb<=2,.old=gb==1,
        .four=gb!=2,.after=gb==1?1120u:12u,.slow=gb==2};
}
static void exercise(unsigned gb) {
    Mock m=device(gb);
    SdCard card;
    assert(sd_start(&card,bus(&m)));
    Blocks b=sd_device(&card);
    assert(card.id[0]==0x12345678 && b.count==m.sectors && card.wide==m.four);
    assert(m.clock==(m.slow?10000000u:24000000u));
    u8 sector[512]={0};
    for(u32 i=0;i<512;i++) sector[i]=(u8)(i+gb);
    u32 index=m.sectors-1;
    m.offset=m.bytes?index*512:index;
    assert(b.write(b.user,index,sector,1) && m.programs==1 && !m.busy);
    memset(sector,0,512);
    assert(b.read(b.user,index,sector,1) && !memcmp(sector,m.sector,512));
    u32 before=m.commands;
    assert(!b.write(b.user,index,sector,2) && !b.read(b.user,index,sector,0));
    assert(!b.read(b.user,index+1,sector,1) && !b.write(b.user,0xffffffff,sector,2));
    assert(m.commands==before);
    m.inject=SD_CRC; m.required=24;
    assert(!b.write(b.user,index,sector,1) && m.commands==before+1 && !card.ready);
    assert(!b.write(b.user,index,sector,1) && !sd_device(&card).count);
}
int main(void) {
    for(unsigned gb=1;gb<=128;gb*=2) exercise(gb);
    SdCard card;
    int bad[]={8,55,41,3,9,13};
    for(unsigned i=0;i<sizeof bad/sizeof *bad;i++) {
        Mock m=device(32); m.wrong=bad[i];
        assert(!sd_start(&card,bus(&m)) && !card.ready && !m.programs);
    }
    Mock m=device(32); m.after=2000;
    assert(!sd_start(&card,bus(&m)) && m.delay>1000 && m.delay<2000 && card.error==SD_NOREPLY);
    m=device(1); m.inject=SD_CRC; m.required=8;
    assert(!sd_start(&card,bus(&m)) && card.error==SD_CRC);
    m=device(2); m.readonly=true;
    assert(sd_start(&card,bus(&m)) && !sd_device(&card).write);
    m=device(16); m.wrong=17;
    assert(sd_start(&card,bus(&m)));
    u8 buf[512];
    assert(!sd_device(&card).read(&card,0,buf,1) && card.error==SD_REMOVED);
    m.present=true;
    assert(!sd_device(&card).count);
    m=device(32); m.observed=true;
    assert(sd_start(&card,bus(&m)) && card.sectors==61071360u && card.block_address);
    m=device(64);
    SdBus one=bus(&m); one.lanes=1;
    assert(sd_start(&card,one) && m.lanes==1 && !card.wide);
    m.busy=2000;
    assert(!sd_device(&card).sync(&card) && card.error==SD_NOREPLY);
    puts("PASS  Native SD protocol 1–128 GiB, old and new SDSC, SDHC, SDXC, slow initialization, protection and removal");
}
