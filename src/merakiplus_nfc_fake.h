/* merakiplus_nfc_fake.h — TEST ONLY: a register-level model of an RC522/FM175xx reader with one MIFARE Classic tag,
 * used instead of /dev/i2c-1 by the test build (`-DMERAKIPLUS_NFC_FAKE`, build/merakiplus_nfc_fake). Never part of the
 * shipped helper. It models what the driver relies on — FIFO, CommandReg (SoftReset/Transceive/MFAuthent), ComIrqReg,
 * ErrorReg, ControlReg last bits, Status2Reg Crypto1, TxControlReg antenna — and an ISO 14443-3 tag state machine
 * (IDLE/HALT -> READY -> ACTIVE -> AUTH). It does not emulate Crypto1 itself: authentication compares the key.
 *
 * Environment (tests/test_nfc.py):
 *   MERAKIPLUS_NFC_TAG        a "slot" file; its first line is the .mct on the reader plus optional knobs, re-read at every
 *                             antenna-on:  <path.mct> [uid=<8|14 hex>] [sak=<hex>] [keya=<12 hex>] [remove_after=<n reads>]
 *                             [ro=1] (every block is write-protected: NAK) [drop_write=1] (the tag leaves between command and data)
 *                             [tear_after=<n>] (the tag leaves at its n+1-th WRITE: a write cut off part-way)
 *                             missing/empty = no tag. remove_after: the tag leaves after n READs (until the slot changes).
 *                             What the driver writes is kept in memory for that .mct path for the rest of the process;
 *                             [persist=1] also keeps it in <path>.written (an .mct read instead of <path>), across processes.
 *   MERAKIPLUS_NFC_LOG        append one line per chip-level event: open, close, softreset, version, antenna-on,
 *                             antenna-off, crypto1-off, wupa, reqa, anticoll <cl>, select <cl>, auth <blk> ok|fail,
 *                             read <blk>, hlta, "write <blk> <hex>" (block 1 and the data blocks of sectors 1..8 only, each
 *                             authenticated to its sector, honouring the trailer's access bits), and "WRITE-CLASS COMMAND 0x.."
 *                             for any other write: block 0, block 2, a sector trailer, a block past 34, a WRITE without a valid
 *                             CRC or authentication, INCREMENT/DECREMENT/RESTORE/TRANSFER, an Ultralight WRITE (then the process
 *                             exits with code 86).
 *   MERAKIPLUS_NFC_FAKE_CHIP  "absent" (the bus cannot be opened), "ver0" (VersionReg reads 0), or a hex VersionReg value
 *                             (default 0x92). */
#define FAKE_EXIT_WRITE 86
static struct {
    uint8_t reg[64], fifo[64]; int fifo_n, fifo_r, cmd, crypto, ant, err, last_bits;
    char slot[600];                                   /* the slot line the tag was loaded from */
    int persist, present, removed, reads, writes, remove_after, tear_after, ro, drop_write, wpend; char wpath[600], slotpath[600]; uint64_t wset; uint8_t wblk[64][16];
    uint8_t blk[64][16], uid[7], keya[6], sak; int uidn;
    enum { TS_OFF=0, TS_IDLE, TS_HALT, TS_READY, TS_READY2, TS_ACTIVE, TS_AUTH } ts; int ts_halted, auth_sec, cl1_done;
} M;
static void mlog(const char*fmt,...){
    const char*p=getenv("MERAKIPLUS_NFC_LOG"); if(!p||!*p) return;
    char b[200]; va_list a; va_start(a,fmt); int n=vsnprintf(b,sizeof b-1,fmt,a); va_end(a); if(n<0) return; if(n>(int)sizeof b-2) n=(int)sizeof b-2;
    b[n++]='\n';
    int fd=open(p,O_WRONLY|O_CREAT|O_APPEND,0644); if(fd>=0){ if(write(fd,b,(size_t)n)<0){} close(fd); }
}
static int hexn(const char*h,uint8_t*o,int n){ for(int i=0;i<n;i++){ unsigned v; char t[3]={h[2*i],h[2*i+1],0}; if(!isxdigit((unsigned char)t[0])||!isxdigit((unsigned char)t[1])||sscanf(t,"%2x",&v)!=1) return 0; o[i]=(uint8_t)v; } return 1; }
static void m_load_tag(void){
    const char*sp=getenv("MERAKIPLUS_NFC_TAG"); char line[600]="";
    if(sp&&*sp){ FILE*f=fopen(sp,"r"); if(f){ if(!fgets(line,sizeof line,f)) line[0]=0; fclose(f); } }
    line[strcspn(line,"\r\n")]=0;
    if(strcmp(line,M.slot)){ snprintf(M.slot,sizeof M.slot,"%s",line); M.removed=0; M.reads=0; M.writes=0; }
    M.present=0; if(!line[0]||M.removed) return;
    char cp[600]; snprintf(cp,sizeof cp,"%s",line);
    char*path=strtok(cp," "); if(!path) return;
    char wp[620]; snprintf(wp,sizeof wp,"%s.written",path);
    int persist=strstr(line," persist=1")!=NULL;
    FILE*f=persist?fopen(wp,"r"):NULL; if(!f) f=fopen(path,"r"); if(!f) return;
    memset(M.blk,0,sizeof M.blk); char l[128]; int sec=-1,ln=0;
    while(fgets(l,sizeof l,f)){
        l[strcspn(l,"\r\n")]=0;
        if(!strncmp(l,"+Sector:",8)){ sec=atoi(l+8); ln=0; continue; }
        if(sec>=0&&sec<16&&ln<4&&strlen(l)>=32){ for(int i=0;i<16;i++){ char t[3]={l[2*i],l[2*i+1],0}; unsigned v=0; if(t[0]!='-') sscanf(t,"%2x",&v); M.blk[sec*4+ln][i]=(uint8_t)v; } ln++; }
    }
    fclose(f);
    memcpy(M.uid,M.blk[0],4); M.uidn=4; M.sak=M.blk[0][5]?M.blk[0][5]:0x08;
    if(M.wset&&!strcmp(M.wpath,path)) for(int b=0;b<64;b++) if(M.wset>>b&1) memcpy(M.blk[b],M.wblk[b],16);   /* what the driver wrote earlier in this run */
    snprintf(M.slotpath,sizeof M.slotpath,"%s",path);
    memset(M.keya,0xFF,6); M.remove_after=-1; M.tear_after=-1; M.ro=M.drop_write=0;
    for(char*k=strtok(NULL," ");k;k=strtok(NULL," ")){
        if(!strncmp(k,"uid=",4)){ int n=(int)strlen(k+4)/2; if((n==4||n==7)&&hexn(k+4,M.uid,n)) M.uidn=n; }
        else if(!strncmp(k,"sak=",4)){ uint8_t s; if(hexn(k+4,&s,1)) M.sak=s; }
        else if(!strncmp(k,"keya=",5)) hexn(k+5,M.keya,6);
        else if(!strncmp(k,"remove_after=",13)) M.remove_after=atoi(k+13);
        else if(!strncmp(k,"tear_after=",11)) M.tear_after=atoi(k+11);
        else if(!strcmp(k,"ro=1")) M.ro=1;
        else if(!strcmp(k,"drop_write=1")) M.drop_write=1;
    }
    M.persist=persist;
    M.present=1;
}
static void m_persist(void){                                                            /* persist=1: the tag as written, as an .mct */
    char wp[620]; snprintf(wp,sizeof wp,"%s.written",M.slotpath); FILE*f=fopen(wp,"w"); if(!f) return;
    for(int sec=0;sec<16;sec++){ fprintf(f,"+Sector: %d\n",sec); for(int b=0;b<4;b++){ for(int i=0;i<16;i++) fprintf(f,"%02X",M.blk[sec*4+b][i]); fprintf(f,"\n"); } }
    fclose(f);
}
static int bus_open(void){
    bus_err=0; const char*c=getenv("MERAKIPLUS_NFC_FAKE_CHIP");
    if(c&&!strcmp(c,"absent")) return 0;
    if(bus_fd<0){ memset(M.reg,0,sizeof M.reg); M.ant=0; M.ts=TS_OFF; }
    bus_fd=1; mlog("open"); return 1;
}
static void bus_close(void){ if(bus_fd>=0) mlog("close"); bus_fd=-1; }
static void m_reply(const uint8_t*b,int n,int last_bits){ memcpy(M.fifo,b,(size_t)n); M.fifo_n=n; M.fifo_r=0; M.last_bits=last_bits; M.reg[R_COMIRQ]|=0x30; M.err=0; }
static void m_timeout(void){ M.fifo_n=0; M.fifo_r=0; M.reg[R_COMIRQ]|=0x01; M.err=0; }
static void m_to_idle(void){ M.ts=M.ts_halted?TS_HALT:TS_IDLE; M.crypto=0; }
static void m_transceive(int txbits){
    uint8_t f[64]; int n=M.fifo_n; memcpy(f,M.fifo,(size_t)n); M.fifo_n=0;
    if(M.wpend){                                                                         /* the 16 data bytes of an allowed write */
        int b=M.wpend; M.wpend=0; uint8_t a=0x0A; uint16_t c=n==18?crc_a(f,16):0;
        if(!M.present||!M.ant||n!=18||f[16]!=(uint8_t)c||f[17]!=(uint8_t)(c>>8)){ m_to_idle(); m_timeout(); return; }
        memcpy(M.blk[b],f,16);
        if(strcmp(M.wpath,M.slotpath)){ M.wset=0; snprintf(M.wpath,sizeof M.wpath,"%s",M.slotpath); }
        memcpy(M.wblk[b],f,16); M.wset|=(uint64_t)1<<b; M.writes++;
        char h[33]; for(int i=0;i<16;i++) snprintf(h+2*i,3,"%02x",f[i]);
        mlog("write %d %s",b,h); if(M.persist) m_persist(); m_reply(&a,1,4); return;
    }
    if(n==4&&f[0]==0xA0){                                                                /* WRITE: only block 1 and the data blocks of sectors 1..8 */
        int b=f[1]; uint16_t c=crc_a(f,2);
        int allowed=f[2]==(uint8_t)c&&f[3]==(uint8_t)(c>>8)&&M.ts==TS_AUTH&&b/4==M.auth_sec&&(b==1||(b>=4&&b<=34&&b%4!=3));
        if(!allowed){ mlog("WRITE-CLASS COMMAND 0x%02X block %d",f[0],b); _exit(FAKE_EXIT_WRITE); }
        if(!M.present||!M.ant){ m_timeout(); return; }
        if(M.drop_write||(M.tear_after>=0&&M.writes>=M.tear_after)){ M.removed=1; M.present=0; m_timeout(); return; }
        const uint8_t*tr=M.blk[b/4*4+3]; int j=b%4;                                      /* access bits: C1C2C3 = 000 lets key A write */
        int bits=((tr[7]>>(4+j))&1)|((tr[8]>>j)&1)|((tr[8]>>(4+j))&1);
        uint8_t a=(M.ro||(b>=4&&bits))?0x04:0x0A;
        if(a==0x04) m_to_idle(); else M.wpend=b;
        m_reply(&a,1,4); return;
    }
    if(n>0){ uint8_t c=f[0]; if(c==0xA0||c==0xA2||c==0xC0||c==0xC1||c==0xC2||c==0xB0){ mlog("WRITE-CLASS COMMAND 0x%02X",c); _exit(FAKE_EXIT_WRITE); } }
    int alive=M.present&&M.ant&&M.ts!=TS_OFF;
    if(txbits==7&&n==1&&(f[0]==0x52||f[0]==0x26)){
        mlog(f[0]==0x52?"wupa":"reqa");
        if(alive&&(M.ts==TS_IDLE||(f[0]==0x52&&M.ts==TS_HALT))){ uint8_t a[2]={(uint8_t)(M.uidn==7?0x44:0x04),0x00}; M.ts=TS_READY; M.cl1_done=0; m_reply(a,2,0); }
        else { if(alive&&M.ts!=TS_HALT) m_to_idle(); m_timeout(); }
        return;
    }
    if(!alive){ m_timeout(); return; }
    if(n==2&&(f[0]==0x93||f[0]==0x95)&&f[1]==0x20){
        int cl=f[0]==0x95?2:1; mlog("anticoll %d",cl);
        if((cl==1&&M.ts!=TS_READY)||(cl==2&&M.ts!=TS_READY2)){ m_to_idle(); m_timeout(); return; }
        uint8_t r[5];
        if(cl==1&&M.uidn==7){ r[0]=0x88; memcpy(r+1,M.uid,3); } else if(cl==1) memcpy(r,M.uid,4); else memcpy(r,M.uid+3,4);
        r[4]=(uint8_t)(r[0]^r[1]^r[2]^r[3]); m_reply(r,5,0); return;
    }
    if(n>=3){ uint16_t c=crc_a(f,(size_t)n-2); if(f[n-2]!=(uint8_t)c||f[n-1]!=(uint8_t)(c>>8)){ m_to_idle(); m_timeout(); return; } }   /* a bad CRC: the tag stays silent */
    if(n==9&&(f[0]==0x93||f[0]==0x95)&&f[1]==0x70){
        int cl=f[0]==0x95?2:1; mlog("select %d",cl);
        uint8_t want[5]; if(cl==1&&M.uidn==7){ want[0]=0x88; memcpy(want+1,M.uid,3); } else if(cl==1) memcpy(want,M.uid,4); else memcpy(want,M.uid+3,4);
        want[4]=(uint8_t)(want[0]^want[1]^want[2]^want[3]);
        if((cl==1&&M.ts!=TS_READY)||(cl==2&&M.ts!=TS_READY2)||memcmp(f+2,want,5)){ m_to_idle(); m_timeout(); return; }
        uint8_t s=(cl==1&&M.uidn==7)?0x04:M.sak; uint8_t r[3]={s,0,0}; uint16_t c=crc_a(r,1); r[1]=(uint8_t)c; r[2]=(uint8_t)(c>>8);
        M.ts=(cl==1&&M.uidn==7)?TS_READY2:TS_ACTIVE; m_reply(r,3,0); return;
    }
    if(n==4&&f[0]==0x50&&f[1]==0x00){ mlog("hlta"); if(M.ts==TS_ACTIVE||M.ts==TS_AUTH){ M.ts=TS_HALT; M.ts_halted=1; M.crypto=0; } m_timeout(); return; }
    if(n==4&&f[0]==0x30){
        int b=f[1]; mlog("read %d",b);
        if(M.ts!=TS_AUTH||b/4!=M.auth_sec||b>63){ uint8_t nak=0x04; m_to_idle(); m_reply(&nak,1,4); return; }
        if(M.remove_after>=0&&M.reads>=M.remove_after){ M.removed=1; M.present=0; m_timeout(); return; }
        M.reads++;
        uint8_t r[18]; memcpy(r,M.blk[b],16);
        if(b%4==3) memset(r,0,6);                                                /* a trailer never shows key A */
        uint16_t c=crc_a(r,16); r[16]=(uint8_t)c; r[17]=(uint8_t)(c>>8); m_reply(r,18,0); return;
    }
    m_to_idle(); m_timeout();
}
static void m_mfauth(void){
    uint8_t*f=M.fifo; int n=M.fifo_n; M.fifo_n=0;
    int blk=n>=2?f[1]:-1;
    int ok=M.present&&M.ant&&n==12&&f[0]==0x60&&(M.ts==TS_ACTIVE||M.ts==TS_AUTH)&&blk>=0&&blk<64&&!memcmp(f+2,M.keya,6)&&!memcmp(f+8,M.uid+M.uidn-4,4);
    mlog("auth %d %s",blk,ok?"ok":"fail");
    if(ok){ M.crypto=1; M.ts=TS_AUTH; M.auth_sec=blk/4; M.reg[R_COMIRQ]|=0x10; }
    else { if(M.present&&M.ant&&M.ts!=TS_OFF) m_to_idle(); M.crypto=0; M.reg[R_COMIRQ]|=0x01; }
}
static void W(uint8_t reg,uint8_t v){
    if(bus_err||bus_fd<0){ bus_err=1; return; }
    reg&=0x3F;
    switch(reg){
    case R_CMD:
        M.cmd=v&0x0F;
        if(M.cmd==C_SOFTRESET){ mlog("softreset"); memset(M.reg,0,sizeof M.reg); M.fifo_n=0; M.crypto=0; if(M.ant) mlog("antenna-off"); M.ant=0; M.ts=TS_OFF; M.cmd=C_IDLE; }
        else if(M.cmd==C_MFAUTH){ m_mfauth(); M.cmd=C_IDLE; }
        break;
    case R_BITFRAME: if((v&0x80)&&M.cmd==C_TRANSCEIVE){ m_transceive(v&7); M.cmd=C_IDLE; } M.reg[reg]=(uint8_t)(v&0x7F); break;
    case R_FIFOLVL: if(v&0x80){ M.fifo_n=0; M.fifo_r=0; } break;
    case R_FIFO: if(M.fifo_n<64) M.fifo[M.fifo_n++]=v; break;
    case R_COMIRQ: if(v&0x80) M.reg[reg]|=(uint8_t)(v&0x7F); else M.reg[reg]&=(uint8_t)~v; break;
    case R_STATUS2: if(!(v&0x08)){ M.crypto=0; mlog("crypto1-off"); if(M.ts==TS_AUTH) M.ts=TS_ACTIVE; } break;
    case R_TXCTL:
        if((v&3)&&!M.ant){ M.ant=1; mlog("antenna-on"); m_load_tag(); M.ts=TS_IDLE; M.ts_halted=0; M.crypto=0; }
        else if(!(v&3)){ mlog("antenna-off"); M.ant=0; M.ts=TS_OFF; M.crypto=0; }
        M.reg[reg]=v; break;
    default: M.reg[reg]=v;
    }
}
static uint8_t R(uint8_t reg){
    if(bus_err||bus_fd<0){ bus_err=1; return 0; }
    reg&=0x3F;
    switch(reg){
    case R_CMD: return (uint8_t)M.cmd;
    case R_VERSION: { const char*c=getenv("MERAKIPLUS_NFC_FAKE_CHIP"); mlog("version"); if(c&&!strcmp(c,"ver0")) return 0; if(c&&*c&&strcmp(c,"absent")) return (uint8_t)strtol(c,NULL,16); return 0x92; }
    case R_ERR: return (uint8_t)M.err;
    case R_STATUS2: return (uint8_t)(M.crypto?0x08:0x00);
    case R_FIFO: return M.fifo_r<M.fifo_n?M.fifo[M.fifo_r++]:0;
    case R_FIFOLVL: return (uint8_t)(M.fifo_n-M.fifo_r);
    case R_CONTROL: return (uint8_t)(M.last_bits&7);
    case R_TXCTL: return (uint8_t)(M.reg[reg]|(M.ant?3:0));
    default: return M.reg[reg];
    }
}
