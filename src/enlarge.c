#include "enlarge.h"

_Static_assert(sizeof(Enlargement)<=sizeof(Scratch),"enlargement fits developer scratch");
_Static_assert(PRINT_W*PRINT_H*3/2<=VIDEO_PLANE,"plane holds complete image");

/* Centre sampling with the same 8-bit fractions as the streaming JPEG
 * writer. Precompute horizontal weights once for each of the two pitches. */
static Blend axis(int i,int length,int target,int step) {
    int pos=limit(((2*i+1)*length*128)/target-128,0,(length-1)*256);
    int l=pos>>8;
    return (Blend){l*step,(l+((pos&255)!=0))*step,pos&255};
}
static int row(int i,int width,int chroma) {
    return (chroma?3*i+1:3*(i/2)+2*(i&1))*width;
}
static void stretch(const u8 *src,u8 *dst,int width,int y,int c,const Blend *columns) {
    int step=c?2:1,offset=c?c-1:0,n=PRINT_W/step;
    Blend vertical=axis(y,(3*width/4)/step,PRINT_H/step,1);
    const u8 *a=src+row(vertical.left,width,c)+offset;
    const u8 *b=src+row(vertical.right,width,c)+offset;
    for(int x=0;x<n;x++) {
        int l=columns[x].left,r=columns[x].right,f=columns[x].weight;
        int top=(a[l]<<8)+(a[r]-a[l])*f;
        int bottom=(b[l]<<8)+(b[r]-b[l])*f;
        dst[x*step+offset]=((top<<8)+(bottom-top)*vertical.weight+32768)>>16;
    }
}

bool enlarge_still(VideoFrame *frame,unsigned width,Enlargement *work) {
    if(!frame || !work || (width!=800 && width!=960)) return false;
    Blend *y=work->column,*uv=y+PRINT_W;
    for(unsigned x=0;x<PRINT_W;x++) y[x]=axis(x,width,PRINT_W,1);
    for(unsigned x=0;x<PRINT_W/2;x++) uv[x]=axis(x,width/2,PRINT_W/2,2);
    /* A group is Y, CbCr, Y. Expand backwards. All source groups needed
     * by earlier output fit before this destination. Stage the one group
     * that can overlap itself before writing into the shared plane. */
    u8 *p=frame->plane;
    for(int i=PRINT_H/2-1;i>=0;i--) {
        u8 *target=p+i*3*PRINT_W;
        u8 *line=i<2?work->output:target;
        stretch(p,line,width,2*i,0,y);
        stretch(p,line+PRINT_W,width,i,1,uv);
        stretch(p,line+PRINT_W,width,i,2,uv);
        stretch(p,line+2*PRINT_W,width,2*i+1,0,y);
        if(line!=target) bytes(target,line,3*PRINT_W);
    }
    return true;
}
