/*
 * v008 simulator experiment only. Excluded from distributed camera modules.
 * At 0x6df60 the native JPEG task has chosen its file, prepared its JPEG
 * header, allocated both buffers and is about to set the sensor request
 * byte to 8. The completion path at 0x6e3b8 normally runs after it clears.
 * Only model a direct handoff for a previously validated RAW with a fully
 * idle request pair and the known normal/custom 4:3 geometry.
 */
static int direct_request(volatile u32 *context){
    int mode=active;
    if(!pending || !busy || quarantined || !raw_on || (mode>0 && mode<12) ||
       (u32)context!=0x14ac2c || context[1]!=800 || context[2]!=600 ||
       context[3]!=1440 || context[4]!=1080 || context[5]<0x1a0000 ||
       context[5]>0x800000-720000 || context[6]<0x1a0000 ||
       context[6]>0x800000-1440*32*3 || context[7]!=32 ||
       context[8]!=0x22 || context[9]!=0x6db18 ||
       (BYTE(0x10726c)!=7 && BYTE(0x10726c)!=8) || verify() ||
       !((int(*)(void))0x6c1d4)())return ((int(*)(volatile u32 *))0xe7c8)(context);
    ((void(*)(int))0x6bc58)(0);
    int stamp=((int(*)(void))0x1f07c)();
    ((void(*)(int))0x6e0a0)(stamp);
    return 0;
}
static void direct_install(void){
    if(WORD(0x6b99c)==0x149368 && WORD(0x6e3c8)==0xebfff622 && WORD(0x6e3d0)==0xebffff32)
        patch32(0x6df60,0xeafe8218,branch(0x6df60,(u32)direct_request)&~0x01000000u);
}
