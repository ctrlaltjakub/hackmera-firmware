#include "usb.h"
#include "media.h"
#include "block_image.h"
#include <string.h>

static Usb device;
static u8 reply[1024],setup[8];
static UsbIdentity identity={0xffff,0xfffe,0x0100,45,true}; /* test process only */
static Camera camera;
static u8 *payload;
static int control(u8 type,u8 req,u16 value,u16 index,u16 len) {
    setup[0]=type;
    setup[1]=req;
    store16(setup+2,value);store16(setup+4,index);store16(setup+6,len);
    return usb_control(&device,setup,payload,type&128?0:len,reply,sizeof reply);
}
static void enumerate(bool webcam,bool fast) {
    assert(!usb_receive(&device,reply,1));
    assert(control(0x80,6,0x100,0,8)==8 && reply[7]==64);
    assert(control(0x80,6,0x100,0,255)==18 && read16(reply+8)==identity.vendor && read16(reply+10)==identity.product);
    assert(control(0x80,6,0x600,0,10)==10);
    assert(control(0x80,6,0x300,0,255)==4 && read16(reply+2)==0x409);
    assert(control(0x80,6,0x301,0x409,255)==18 && reply[2]=='H');
    assert(control(0x80,6,0x303,0x409,255)==-1);
    assert(control(0,5,21,0,0)==0 && device.address==21);
    for(int alt=0;alt<2;alt++) {
        unsigned value=alt?0x700:0x200;
        assert(control(0x80,6,value,0,9)==9);
        unsigned len=read16(reply+2);
        assert(len==(webcam?152:32) && len==(unsigned)control(0x80,6,value,0,len));
        unsigned interfaces=0,endpoints=0,bytes=0;
        bool high=alt?!fast:fast;
        for(unsigned pos=0;pos<len;pos+=reply[pos]) {
            const u8 *p=reply+pos;
            assert(p[0]>=2 && pos+p[0]<=len);
            if(p[1]==4) interfaces++;
            if(p[1]==5) {
                endpoints++;
                assert(read16(p+4)==(webcam?(high?1024:1023):(high?512:64)));
            }
            if(p[1]==36 && p[2]==7) {
                assert(read16(p+5)==(high?1280:320) && read16(p+7)==(high?720:240));
                assert(read32(p+26)==(high?333333:1000000));
            }
            bytes+=p[0];
        }
        assert(bytes==len && interfaces==(webcam?3:1) && endpoints==(webcam?1:2));
    }
    assert(control(0,9,1,0,0)==0 && control(0x80,8,0,0,1)==1 && reply[0]==1);
    assert(control(0,5,24,0,0)==-1);
    assert(control(0x40,0x48,1,0,0)==-1);
    assert(control(0xc0,0x48,0,0,64)==-1);
    assert(control(0xc0,0x48,1,0,64)==64 && same(reply,"HMU1",4));
}
static u8 frame[260000], image[1280*720*2];
static unsigned used;
static bool emit(void *ctx,const void *src,u32 n) {
    (void)ctx;
    assert(n<=sizeof frame-used);
    bytes(frame+used,src,n);
    used+=n;
    return true;
}
static void webcam(bool fast) {
    camera.mode=USB_WEBCAM;
    camera.card=false;
    camera.sensor_ready=false;
    assert(!usb_begin(&device,&camera,NULL,identity,fast));
    camera.sensor_ready=true;
    assert(usb_begin(&device,&camera,NULL,identity,fast));
    enumerate(true,fast);
    assert(control(1,11,1,1,0)==-1);
    assert(control(0xa1,0x85,0x100,1,2)==2 && read16(reply)==34);
    assert(control(0xa1,0x86,0x100,1,1)==1 && reply[0]==3);
    assert(control(0xa1,0x87,0x100,1,34)==34);
    u8 request[34];bytes(request,reply,34);payload=request;
    request[3]=9;
    assert(control(0x21,1,0x200,1,34)==-1 && !device.committed);
    assert(control(0xa1,0x81,0x200,0,1)==1 && reply[0]==4);
    assert(control(0x21,1,0x100,1,26)==0);
    assert(control(0xa1,0x81,0x100,1,34)==34 && reply[3]==1);
    assert(read32(reply+22)==(fast?1024:1023));
    bytes(request,reply,34);
    assert(control(0x21,1,0x200,1,34)==0);
    assert(control(1,11,1,1,0)==0);
    payload=NULL;
    int w=fast?1280:320,h=fast?720:240;
    memset(image,128,sizeof image);
    for(int y=0;y<h;y++) for(int x=0;x<w;x++) image[y*w+x]=16+x*219/w;
    used=0;
    assert(write_jpeg((Stream){.write=emit},NULL,image,w,h,w,h));
    assert(!usb_frame(&device,frame,used-1) && !usb_frame(&device,frame,260001));
    for(unsigned i=0;i<3;i++) {
        assert(usb_frame(&device,frame,used));
        assert(!usb_frame(&device,frame,used));
        assert(!usb_transmit(&device,reply,200));
        FILE *out=i==0?fopen(fast?"build/hd.jpg":"build/small.jpg","wb"):NULL;
        unsigned total=0,end=0,n;
        while((n=usb_transmit(&device,reply,sizeof reply))) {
            assert(reply[0]==2 && (reply[1]&1)==!(i%2) && !end && n>=2);
            assert(same(reply+2,frame+total,n-2));
            if(out) assert(fwrite(reply+2,1,n-2,out)==n-2);
            total+=n-2;
            if(i==1) usb_missed(&device);
            end=reply[1]&0x42;
        }
        if(out) assert(!fclose(out));
        if(i==1) assert(total<used && end==0x42);
        else assert(total==used && end==2);
    }
    assert(control(1,11,0,1,0)==0 && !usb_frame(&device,frame,used));
    assert(usb_end(&device));
}
static void disk(void) {
    TestCard d;
    Volume v;
    Blocks b=make_image(&d,"build/usb-device.img",131072);
    camera.mode=USB_CARD;
    camera.card=true;
    camera.sensor_ready=true;
    camera.battery=2;
    camera.now=(Clock){2026,12,28,12,42,18};
    camera.settings.generation=42;
    camera.settings.config_id=0xfebd084c;
    assert(storage_begin(&v,b,camera.now) && storage_format(&v,true));
    assert(usb_begin(&device,&camera,&v,identity,true));
    device.info=(UsbInfo){.board=17,.sensor=0x140a,.major=1,.minor=4,.patch=2,
        .build=217,.uptime=483,.sequence=33,.charging=true,.external_power=true,.confirmed_boot=true};
    enumerate(false,true);
    FILE *status=fopen("build/info.bin","wb");
    assert(status && fwrite(reply,1,64,status)==64 && !fclose(status));
    assert(control(0xa1,0xfe,0,0,1)==1 && !reply[0]);
    assert(!usb_receive(&device,reply,1));
    assert(control(0x82,0,0,0x81,2)==2 && reply[0]);
    assert(control(0x21,0xff,0,0,0)==0);
    assert(control(2,1,0,0x81,0)==0 && control(2,1,0,2,0)==0);
    assert(control(0x82,0,0,0x81,2)==2 && !reply[0]);
    u8 command[31]={0};
    store32(command,0x43425355);
    command[14]=6;
    assert(usb_receive(&device,command,sizeof command) && usb_transmit(&device,reply,sizeof reply)==13);
    assert(!reply[12]);
    usb_reset(&device,false);
    enumerate(false,false);
    assert(usb_end(&device) && storage_local(&v));
    storage_lost(&v);
    assert(!fclose(d.disk));
}
int main(void) {
    camera.attached=true;
    disk();
    webcam(false);
    webcam(true);
    puts("PASS  USB enumeration, status, disk recovery, camera format negotiation, frame IDs and packet loss");
}
