/* Optional arguments point at matching HMR, JPEG and DNG files from a
 * legacy card. Open inputs read-only. Never output the images. */
#include "media.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static u32 prefix(const char *path,void *dst,unsigned len) {
    FILE *f=fopen(path,"rb");
    assert(f && fread(dst,1,len,f)==len && !fseek(f,0,SEEK_END));
    long count=ftell(f);
    assert(count>0 && count<=0x7fffffff && !fclose(f));
    return count;
}
static void check(const char *record,const char *jpg,const char *raw,bool legacy) {
    u8 meta[100],jpeg[JPEG_PREFIX],dng[DNG_HEADER];
    assert(prefix(record,meta,sizeof meta)==sizeof meta);
    u32 bytes=prefix(jpg,jpeg,sizeof jpeg);
    u32 length=prefix(raw,dng,sizeof dng);
    if(legacy && read32(meta+8)!=bytes) {
        assert(!matching_raw(meta,bytes,dng,length));
        puts("PASS  A reused JPEG number with stale metadata leaves the unrelated RAW file alone");
        return;
    }
    assert(matching_raw(meta,bytes,dng,length));
    assert(!matching_raw(meta,bytes+1,dng,length));
    assert(!matching_raw(meta,bytes,dng,length+1));
    if(!legacy) {
        assert(matches_exposure(jpeg,dng));
        dng[832]=dng[832]=='a'?'b':'a';
        assert(!matches_exposure(jpeg,dng));
        dng[832]=jpeg[12+384];
        jpeg[12+192]='9';
        assert(!matches_exposure(jpeg,dng));
    }
    dng[legacy?437:549]^=1;
    assert(!matching_raw(meta,bytes,dng,length));
}
int main(int argc,char **argv) {
    assert((argc-1)%3==0);
    check("build/PICT0000.HMR","build/PICT0000.JPG","build/PICT0000.DNG",false);
    check("build/PICT0013.HMR","build/PICT0013.JPG","build/PICT0013.DNG",false);
    for(int i=1;i<argc;i+=3) check(argv[i],argv[i+1],argv[i+2],true);
    printf("PASS  Exposure ID, full recipe and length safeguards, including %d private legacy pairs\n",(argc-1)/3);
}
