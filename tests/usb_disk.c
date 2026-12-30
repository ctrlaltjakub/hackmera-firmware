#include "usb_disk.h"
#include "block_image.h"
#include <string.h>

static u8 cb[31], data[512], expected[1024], observed[1024];
static UsbDisk disk;
static Volume v;
static TestCard d;
static Clock now={2026,12,28,12,30,30};

static u8 *prepare(u8 command,unsigned n,int in) {
    clear(cb,sizeof cb);
    store32(cb,0x43425355);
    store32(cb+4,0x87654321);
    store32(cb+8,n);
    cb[12]=in?0x80:0;
    cb[14]=command<32?6:command<96?10:command<160?16:12;
    cb[15]=command;
    return cb+15;
}
static void submit(void) {
    assert(disk.phase==BOT_COMMAND && !disk.halt && disk_out(&disk,cb,sizeof cb));
}
static void clear_halts(void) {
    disk_clear_halt(&disk,HALT_IN);
    disk_clear_halt(&disk,HALT_OUT);
}
static void status(int result,unsigned residue) {
    assert(disk.phase==BOT_STATUS);
    if(disk.halt&HALT_IN) assert(!disk_in(&disk,data,512));
    clear_halts();
    assert(disk_in(&disk,data,512)==13);
    assert(read32(data)==0x53425355 && read32(data+4)==0x87654321);
    assert(read32(data+8)==residue && data[12]==result);
    if(result==2) {
        assert(disk.phase==BOT_RESET);
        disk_reset(&disk,false);
        clear_halts();
    }
    assert(disk.phase==BOT_COMMAND);
}
static void sense(u8 key,u8 asc) {
    prepare(3,18,1)[4]=18;
    submit();
    assert(disk_in(&disk,data,512)==18);
    assert(data[2]==key && data[12]==asc);
    status(0,0);
}
static void matrix(void) {
    /* All thirteen command/data relationships in BOT Table 6.1. */
    struct Case { int host,device,stall,result,amount; } cases[]={
        {0,0,0,0,0},{0,1,0,2,0},{0,-1,0,2,0},
        {64,0,1,0,0},{576,1,1,0,512},{512,1,0,0,512},{64,1,1,2,0},{512,-1,1,2,0},
        {-64,0,2,0,0},{-512,1,2,2,0},{-576,-1,2,0,512},{-512,-1,0,0,512},{-64,-1,2,2,0}
    };
    for(unsigned i=0;i<13;i++) {
        struct Case t=cases[i];
        int n=abs(t.host);
        u8 *c=prepare(!t.device?0:t.device>0?0x28:0x2a,n,t.host>0);
        if(t.device) { c[4]=0x70;c[8]=1; }
        int before=d.writes;
        submit();
        for(int pos=0;pos<t.amount;pos+=disk.packet) {
            if(t.device==1) assert(disk_in(&disk,data,512)==disk.packet);
            else assert(disk_out(&disk,expected+pos,disk.packet));
        }
        assert(disk.halt==t.stall && d.writes-before==(t.amount && t.device==-1));
        status(t.result,n-t.amount);
    }
}
static void inventory(void) {
    prepare(0x12,36,1)[4]=36;
    submit();
    assert(disk_in(&disk,data,512)==36 && data[1]==128 && same(data+8,"Hackmera",8));
    status(0,0);
    prepare(0x25,8,1);
    submit();
    assert(!disk_in(&disk,data,7));
    assert(disk_in(&disk,data,512)==8 && same(data,(u8[]){0,1,255,255,0,0,2,0},8));
    status(0,0);
    u8 *c=prepare(0x9e,32,1);
    c[1]=0x10;c[13]=32;
    submit();
    assert(disk_in(&disk,data,512)==32 && data[5]==1 && data[10]==2);
    status(0,0);
    prepare(0x23,12,1)[8]=12;
    submit();
    assert(disk_in(&disk,data,512)==12 && data[5]==2 && data[8]==2 && data[10]==2);
    status(0,0);
    prepare(0x1a,24,1)[2]=63;cb[19]=24;
    submit();
    assert(disk_in(&disk,data,512)==24 && !data[2] && data[4]==8 && !data[6]);
    status(0,0);
    prepare(0x1e,0,0)[4]=1;
    submit();status(0,0);
    prepare(0x1b,0,0)[4]=2;
    submit();status(1,0);sense(5,0x53);
    prepare(0x1e,0,0);
    submit();status(0,0);
    prepare(0x1b,0,0)[4]=2;
    submit();status(0,0);
    prepare(0,0,0);
    submit();status(1,0);sense(2,0x3a);
    prepare(0x1b,0,0)[4]=3;
    submit();status(0,0);
    prepare(0,0,0);
    submit();status(0,0);
}
static void roundtrip(void) {
    u8 *c=prepare(0xaa,1024,0);
    c[4]=0x70; c[9]=2;
    submit();
    for(unsigned pos=0;pos<1024;pos+=disk.packet) assert(disk_out(&disk,expected+pos,disk.packet));
    assert(!v.changed && !v.writing);
    status(0,0);
    prepare(0x35,0,0);
    submit();status(0,0);
    c=prepare(0xa8,1024,1);
    c[4]=0x70;c[9]=2;
    submit();
    for(unsigned pos=0;pos<1024;pos+=disk.packet) assert(disk_in(&disk,observed+pos,512)==disk.packet);
    assert(same(expected,observed,1024));
    status(0,0);
}
static void malformed(void) {
    int writes=d.writes;
    u8 *c=prepare(0x2a,512,0);
    c[3]=0x02;c[8]=1;
    submit();status(1,512);sense(5,0x21);
    c=prepare(0xaa,512,0);
    c[6]=0x80;c[9]=1;
    submit();status(1,512);sense(5,0x24);
    prepare(0x04,0,0); /* no format through a pass-through command */
    submit();status(1,0);sense(5,0x20);
    for(int i=0;i<6;i++) {
        prepare(0x2a,512,0)[8]=1;
        switch(i) {
        case 0:cb[0]^=1;break;
        case 1:cb[14]=0;break;
        case 2:cb[14]=17;break;
        case 3:cb[13]=1;break;
        case 4:cb[12]=64;break;
        }
        assert(!disk_out(&disk,cb,i==5?30:31));
        clear_halts();
        assert(disk.phase==BOT_RESET && disk.halt==3);
        disk_reset(&disk,false);
        assert(disk.halt==3);
        clear_halts();
    }
    prepare(0x2a,512,0)[8]=1;
    submit();
    assert(!disk_out(&disk,data,17));
    disk_reset(&disk,true);
    assert(d.writes==writes);
    for(unsigned op=0;op<256;op++) {
        prepare(op,0,0);
        submit();
        assert(disk.phase==BOT_STATUS);
        status(disk.status,0);
    }
    assert(d.writes==writes);
}
int main(void) {
    for(int i=0;i<1024;i++) expected[i]=(u8)(i*17+(i>>4));
    Blocks b=make_image(&d,"build/usb.img",131072);
    assert(storage_begin(&v,b,now) && storage_format(&v,true));
    for(unsigned speed=64;speed<=512;speed*=8) {
        v.open_files=1;
        assert(!disk_attach(&disk,&v,speed));
        v.open_files=0;
        assert(!disk_attach(&disk,&v,128));
        assert(disk_attach(&disk,&v,speed) && !storage_local(&v));
        inventory();
        matrix();
        roundtrip();
        malformed();
        assert(disk_detach(&disk) && storage_writable(&v));
    }
    assert(disk_attach(&disk,&v,512));
    u8 *c=prepare(0x2a,1024,0);c[4]=0x70;c[8]=2;
    submit();
    assert(disk_out(&disk,expected,512));
    disk_reset(&disk,false);
    assert(v.unsafe && !v.changed);
    prepare(0x2a,512,0)[8]=1;
    submit();status(1,512);sense(7,0x27);
    assert(disk_detach(&disk) && !storage_writable(&v));
    storage_lost(&v);
    assert(storage_begin(&v,b,now) && storage_mount(&v) && disk_attach(&disk,&v,64));
    d.fail_flush=true;
    c=prepare(0x2a,512,0);c[4]=0x70;c[8]=1;
    submit();
    for(int i=0;i<8;i++) assert(disk_out(&disk,data,64));
    status(1,0);
    assert(v.unsafe && !disk_detach(&disk));
    storage_lost(&v);
    d.fail_flush=false;
    b.write=NULL;
    assert(storage_begin(&v,b,now) && storage_mount(&v) && disk_attach(&disk,&v,64));
    prepare(0x2a,512,0)[8]=1;
    submit();status(1,512);sense(7,0x27);
    prepare(0x28,512,1)[8]=1;
    submit();d.present=false;
    assert(!disk_in(&disk,data,512));status(1,512);
    assert(!disk_detach(&disk));
    storage_lost(&v);
    assert(!fclose(d.disk));
    puts("PASS  USB disk full/high speed, 13 BOT cases, all opcodes, reset, eject, write protection and failed sync");
}
