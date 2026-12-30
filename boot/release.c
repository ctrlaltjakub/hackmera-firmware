#include "release.h"
#include "monocypher-ed25519.h"

static bool blank(const u8 *data,unsigned count) {
    while(count--) if(*data++) return false;
    return true;
}
bool release_same(const Release *a,const Release *b) {
    return a->build==b->build && a->bytes==b->bytes && a->major==b->major &&
        a->minor==b->minor && a->patch==b->patch && same(a->hash,b->hash,64);
}
Update release_header(Trust trust,const u8 *p,unsigned n,Release *out) {
    Hardware h=trust.hardware;
    if(!trust.qualified || !trust.public_key || blank(trust.public_key,32) ||
       !h.board || !h.sensor || !h.display || !h.flash_kib) return FW_UNKNOWN;
    if(!out || !p || n<FW_HEADER) return FW_TRUNCATED;
    if(!same(p,"HMX1",4) || read32(p+4)<1 || read32(p+4)>FW_PROFILES ||
       !read32(p+8) || !p[16] || p[19]!=1 || read16(p+20)!=FW_ABI ||
       !blank(p+22,10) || !blank(p+32+8*read32(p+4),96-8*read32(p+4))) return FW_HEADER_BAD;
    u32 count=read32(p+4),length=read32(p+12);
    if(length<4096 || (length&3) || length>FW_MAX || length+FW_HEADER!=n) return FW_TRUNCATED;
    if(crypto_ed25519_check(p+FW_HEADER_BODY,trust.public_key,p,FW_HEADER_BODY)) return FW_SIGNATURE;
    bool found=false;
    for(unsigned i=0;i<count;i++) {
        const u8 *a=p+32+8*i;
        u16 board=read16(a),sensor=read16(a+2),display=read16(a+4),kib=read16(a+6);
        if(!board || !sensor || !display || kib<2048) return FW_HEADER_BAD;
        for(unsigned j=0;j<i;j++) if(same(a,p+32+8*j,8)) return FW_HEADER_BAD;
        if(board==h.board && sensor==h.sensor && display==h.display && kib==h.flash_kib)
            found=true;
    }
    if(!found) return FW_INCOMPATIBLE;
    *out=(Release){.build=read32(p+8),.bytes=length,.major=p[16],.minor=p[17],.patch=p[18]};
    bytes(out->hash,p+128,64);
    return FW_OK;
}
Update release_check(Trust trust,const u8 *file,unsigned size,Release *out) {
    Update result=release_header(trust,file,size,out);
    if(result!=FW_OK) return result;
    u8 actual[64];
    crypto_sha512(actual,file+FW_HEADER,out->bytes);
    return same(actual,out->hash,64)?FW_OK:FW_HASH;
}
