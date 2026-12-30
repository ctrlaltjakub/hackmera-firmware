#ifndef FAKE_BANKS_H
#define FAKE_BANKS_H
enum { SIZE=4356 };
static u8 bank[2][FW_BANK_BYTES],ram[FW_MAX];
static int mutations,interrupt_at,failure;
static bool power_good,consent,protected,violation;
static unsigned protected_bank;
static bool read_bytes(void *user,unsigned b,u32 off,void *dst,u32 n) {
    (void)user;
    if(b>1 || off>FW_BANK_BYTES || n>FW_BANK_BYTES-off) return false;
    bytes(dst,bank[b]+off,n);
    return true;
}
static bool erase(void *user,unsigned b) {
    (void)user;
    if(b>1 || (protected && b==protected_bank)) return !(violation=true);
    bool interrupted=++mutations==interrupt_at;
    for(unsigned i=0;i<(interrupted?FW_BANK_BYTES/2:FW_BANK_BYTES);i++) bank[b][i]=255;
    return !interrupted;
}
static bool page(void *user,unsigned b,u32 off,const void *src,u32 n) {
    (void)user;
    if(b>1 || (protected && b==protected_bank) || off%256 || n>256 || off>FW_BANK_BYTES-n)
        return !(violation=true);
    for(unsigned i=0;i<n;i++) if(bank[b][off+i]!=255) return !(violation=true);
    bool interrupted=++mutations==interrupt_at;
    if(interrupted && failure==1) power_good=false;
    if(interrupted && failure==2) {
        bytes(bank[b]+off,src,n);
        bank[b][off+n/2]^=1;
        return true;
    }
    bytes(bank[b]+off,src,interrupted?n/2:n);
    return !interrupted;
}
static bool power(void *user) { (void)user;return power_good; }
static bool accept(void *user,const Release *from,const Release *to) {
    (void)user; return consent && from->build+1<=to->build;
}
static Loader loader;
static const Startup complete={true,true,true,true,true,true,true};
static void model(const u8 *test_key,const u8 *prior) {
    loader=(Loader){{NULL,read_bytes,erase,page,power},{{0xface,0x140a,0x9109,2048},test_key,true},accept,NULL};
    interrupt_at=mutations=0;
    protected=violation=false;
    power_good=consent=true;
    erase(NULL,0);
    erase(NULL,1);
    bytes(bank[0],prior,256);
    bytes(bank[0]+FW_CODE,prior+256,SIZE-256);
    for(unsigned i=1;i<=3;i++) {
        u8 *p=bank[0]+i*256;
        bytes(p,i==1?"HMPR":i==2?"HMTR":"HMOK",4);
        store32(p+4,1);
        bytes(p+8,prior+128,64);
    }
    protected=true;protected_bank=0;
    mutations=0;
}

#ifdef HOST_TEST
static void load(const char *file,u8 *dst,unsigned n) {
    FILE *f=fopen(file,"rb");
    CHECK(f && fread(dst,1,n,f)==n && fgetc(f)==EOF && !fclose(f));
}
#endif
#endif
