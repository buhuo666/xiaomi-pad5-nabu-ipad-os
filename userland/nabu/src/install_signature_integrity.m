/* Installation input repair: validate actual code pages, retain signed XML.
 * Shared by the installer companion and the explicit maintenance command.
 * No executable/bundle names, cloud identifiers or application policy here.
 */
#import <Foundation/Foundation.h>
#include <CommonCrypto/CommonDigest.h>
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <mach-o/loader.h>
#include <spawn.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

typedef NS_ENUM(int, NabuSignatureState) {
 NabuSignatureUnsupported=-1, NabuSignatureValid=0,
 NabuSignatureAbsent=1, NabuSignatureStale=2
};
static uint32_t nabuBE32(const void *bytes) {uint32_t v;memcpy(&v,bytes,4);return ntohl(v);}
static BOOL nabuRange(NSUInteger offset,NSUInteger size,NSUInteger total) {return offset<=total&&size<=total-offset;}
static BOOL nabuDigest(uint8_t type,const void *data,NSUInteger size,uint8_t out[48]) {
 if(size>UINT32_MAX)return NO;
 switch(type){case 1:CC_SHA1(data,(CC_LONG)size,out);return YES;case 2:case 3:CC_SHA256(data,(CC_LONG)size,out);return YES;case 4:CC_SHA384(data,(CC_LONG)size,out);return YES;default:return NO;}
}
static NabuSignatureState nabuThinSignature(NSData *data,NSDictionary **entitlements,NSString **reason) {
 *entitlements=nil;*reason=@"unsupported image";
 if(data.length<sizeof(struct mach_header))return NabuSignatureUnsupported;
 const uint8_t *b=data.bytes;struct mach_header h;memcpy(&h,b,sizeof h);
 NSUInteger headerSize=h.magic==MH_MAGIC_64?sizeof(struct mach_header_64):sizeof h;
 if((h.magic!=MH_MAGIC_64&&h.magic!=MH_MAGIC)||!nabuRange(headerSize,h.sizeofcmds,data.length))return NabuSignatureUnsupported;
 NSUInteger at=headerSize,end=at+h.sizeofcmds;uint32_t signatureOffset=0,signatureSize=0;
 for(unsigned i=0;i<h.ncmds;i++) {
  if(!nabuRange(at,8,end))return NabuSignatureUnsupported;
  struct load_command command;memcpy(&command,b+at,8);
  if(command.cmdsize<8||!nabuRange(at,command.cmdsize,end))return NabuSignatureUnsupported;
  if(command.cmd==LC_ENCRYPTION_INFO_64||command.cmd==LC_ENCRYPTION_INFO) {
   if(command.cmdsize<sizeof(struct encryption_info_command))return NabuSignatureUnsupported;
   struct encryption_info_command encryption;memcpy(&encryption,b+at,sizeof encryption);
   if(encryption.cryptid){*reason=@"encrypted image";return NabuSignatureUnsupported;}
  }
  if(command.cmd==LC_CODE_SIGNATURE) {
   if(command.cmdsize<sizeof(struct linkedit_data_command)||signatureOffset)return NabuSignatureUnsupported;
   struct linkedit_data_command sig;memcpy(&sig,b+at,sizeof sig);signatureOffset=sig.dataoff;signatureSize=sig.datasize;
  }
  at+=command.cmdsize;
 }
 if(at!=end)return NabuSignatureUnsupported;
 if(!signatureOffset){*reason=@"no code signature";return NabuSignatureAbsent;}
 if(signatureSize<12||!nabuRange(signatureOffset,signatureSize,data.length))return NabuSignatureUnsupported;
 const uint8_t *s=b+signatureOffset;NSUInteger total=nabuBE32(s+4);unsigned count=nabuBE32(s+8);
 if(nabuBE32(s)!=0xfade0cc0||total<12||total>signatureSize||count>(total-12)/8)return NabuSignatureUnsupported;
 NSMutableArray<NSData *> *directories=[NSMutableArray new];NSMutableDictionary<NSNumber *,NSData *> *blobs=[NSMutableDictionary new];
 for(unsigned i=0;i<count;i++) {
  unsigned slot=nabuBE32(s+12+i*8),off=nabuBE32(s+16+i*8);
  if(!nabuRange(off,8,total))return NabuSignatureUnsupported;
  unsigned length=nabuBE32(s+off+4);if(length<8||!nabuRange(off,length,total))return NabuSignatureUnsupported;
  NSData *blob=[NSData dataWithBytes:s+off length:length];
  if(blobs[@(slot)])return NabuSignatureUnsupported;blobs[@(slot)]=blob;
  if(nabuBE32(s+off)==0xfade0c02&&(slot==0||(slot>=0x1000&&slot<0x1005)))[directories addObject:blob];
  if(slot==5) {
   if(nabuBE32(s+off)!=0xfade7171)return NabuSignatureUnsupported;
   id parsed=[NSPropertyListSerialization propertyListWithData:[blob subdataWithRange:NSMakeRange(8,length-8)] options:0 format:NULL error:nil];
   if(![parsed isKindOfClass:NSDictionary.class])return NabuSignatureUnsupported;*entitlements=parsed;
  }
 }
 if(!directories.count)return NabuSignatureUnsupported;
 if(blobs[@7]&&!*entitlements){*reason=@"DER-only entitlements require a decoder";return NabuSignatureUnsupported;}
 BOOL stale=NO;NSUInteger mismatches=0;
 for(NSData *directory in directories) {
  const uint8_t *cd=directory.bytes;NSUInteger n=directory.length;if(n<44)return NabuSignatureUnsupported;
  unsigned version=nabuBE32(cd+8),hashOffset=nabuBE32(cd+16),special=nabuBE32(cd+24),pages=nabuBE32(cd+28),limit=nabuBE32(cd+32);
  uint8_t hashSize=cd[36],type=cd[37],pageExp=cd[39];unsigned expectedSize=type==1?20:type==2?32:type==3?20:type==4?48:0;
  if(!expectedSize||hashSize!=expectedSize||pageExp>30)return NabuSignatureUnsupported;
  if(version>=0x20100&&(n<48||nabuBE32(cd+44))){*reason=@"scatter code directory";return NabuSignatureUnsupported;}
  if(version>=0x20300&&(n<64||nabuBE32(cd+56)||nabuBE32(cd+60))){*reason=@"64-bit code limit";return NabuSignatureUnsupported;}
  NSUInteger page=pageExp?((NSUInteger)1<<pageExp):limit;
  if(!page||limit>signatureOffset||pages!=(limit+page-1)/page||special>hashOffset/hashSize||!nabuRange(hashOffset,(NSUInteger)pages*hashSize,n))return NabuSignatureUnsupported;
  /* XML/DER values must be tied to the existing CodeDirectory, even when the
   * decrypted or edited code pages no longer match that directory. */
  for(NSNumber *key in @[@5,@7]) {
   NSData *blob=blobs[key];unsigned slot=key.unsignedIntValue;if(!blob)continue;
   uint8_t digest[48];
   if(slot>special||!nabuDigest(type,blob.bytes,blob.length,digest)||memcmp(digest,cd+hashOffset-slot*hashSize,hashSize)) {
    *reason=@"entitlement hash mismatch";return NabuSignatureUnsupported;
   }
  }
  for(unsigned i=0;i<pages;i++) {
   NSUInteger offset=(NSUInteger)i*page,bytes=MIN(page,limit-offset);uint8_t digest[48];
   if(!nabuDigest(type,b+offset,bytes,digest))return NabuSignatureUnsupported;
   if(memcmp(digest,cd+hashOffset+(NSUInteger)i*hashSize,hashSize)){stale=YES;mismatches++;}
  }
 }
 *reason=stale?[NSString stringWithFormat:@"%lu mismatched code-page hashes",(unsigned long)mismatches]:@"code pages and entitlement slots match";
 return stale?NabuSignatureStale:NabuSignatureValid;
}
static NabuSignatureState nabuSignature(NSData *data,NSDictionary **entitlements,NSString **reason) {
 if(data.length<8)return nabuThinSignature(data,entitlements,reason);
 const uint8_t *b=data.bytes;uint32_t magic=nabuBE32(b);
 if(magic!=0xcafebabe&&magic!=0xcafebabf)return nabuThinSignature(data,entitlements,reason);
 *entitlements=nil;*reason=@"invalid universal image";unsigned count=nabuBE32(b+4),stride=magic==0xcafebabe?20:32;
 if(!count||count>(data.length-8)/stride)return NabuSignatureUnsupported;
 NabuSignatureState result=NabuSignatureValid;NSDictionary *shared=nil;
 for(unsigned i=0;i<count;i++) {
  const uint8_t *arch=b+8+i*stride;uint64_t off=nabuBE32(arch+8),size=nabuBE32(arch+12);
  if(stride==32){off=(off<<32)|size;size=((uint64_t)nabuBE32(arch+16)<<32)|nabuBE32(arch+20);}
  if(off<8+(NSUInteger)count*stride||!nabuRange(off,size,data.length))return NabuSignatureUnsupported;
  NSDictionary *ent=nil;NSString *why=nil;NabuSignatureState state=nabuThinSignature([data subdataWithRange:NSMakeRange(off,size)],&ent,&why);
  if(state==NabuSignatureUnsupported){*reason=why;return state;}
  ent=ent?:@{};if(shared&&![shared isEqual:ent]){*reason=@"different per-architecture entitlements";return NabuSignatureUnsupported;}shared=ent;
  if(state>result)result=state;
 }
 *entitlements=shared;*reason=[NSString stringWithFormat:@"validated %u architecture slices; state=%d",count,result];return result;
}
static BOOL nabuMachMagic(uint32_t magic) {return magic==MH_MAGIC||magic==MH_MAGIC_64||magic==0xbebafeca||magic==0xbfbafeca;}
static NSDictionary *nabuInspectSignature(NSString *path) {
 struct stat st;if(lstat(path.fileSystemRepresentation,&st)||!S_ISREG(st.st_mode))return @{@"state":@(-1),@"reason":@"not a regular file"};
 NSData *data=[NSData dataWithContentsOfFile:path options:NSDataReadingMappedIfSafe error:nil];NSDictionary *ent=nil;NSString *reason=nil;
 NabuSignatureState state=nabuSignature(data,&ent,&reason);
 return @{@"state":@(state),@"reason":reason?:@"unreadable",@"entitlements":ent?:@{}};
}
static int nabuNormalizeSignature(NSString *path,NSString *unsignedIdentifier,NSString *backup) {
 NSDictionary *inspection=nabuInspectSignature(path);int state=[inspection[@"state"] intValue];
 if(state==NabuSignatureValid)return 0;
 if(state!=NabuSignatureAbsent&&state!=NabuSignatureStale)return ENOTSUP;
 NSDictionary *ent=inspection[@"entitlements"];
 if(state==NabuSignatureAbsent&&unsignedIdentifier.length)ent=@{@"application-identifier":unsignedIdentifier};
 struct stat st;if(lstat(path.fileSystemRepresentation,&st))return errno;
 NSString *temp=[path stringByAppendingFormat:@".nabu-sign-%@",NSUUID.UUID.UUIDString];NSFileManager *fm=NSFileManager.defaultManager;NSError *error=nil;
 if(![fm copyItemAtPath:path toPath:temp error:&error])return EIO;
 char ep[]="/tmp/nabu-signature-ent-XXXXXX";int fd=mkstemp(ep);if(fd<0){[fm removeItemAtPath:temp error:nil];return errno;}close(fd);
 NSData *plist=[NSPropertyListSerialization dataWithPropertyList:ent format:NSPropertyListXMLFormat_v1_0 options:0 error:nil];int result=0;
 if(![plist writeToFile:@(ep) atomically:NO])result=EIO;
 if(!result) {
  NSString *option=[@"-S" stringByAppendingString:@(ep)];char *args[]={"/var/jb/usr/bin/ldid",(char *)option.UTF8String,"-Cadhoc",(char *)temp.fileSystemRepresentation,NULL};
  char *env[]={"PATH=/var/jb/usr/bin:/var/jb/bin:/usr/bin:/bin","LANG=C",NULL};pid_t pid;int status=0;
  result=posix_spawn(&pid,args[0],NULL,NULL,args,env);
  if(!result){if(waitpid(pid,&status,0)!=pid||!WIFEXITED(status))result=ECHILD;else result=WEXITSTATUS(status);}
 }
 unlink(ep);
 if(!result) {
  NSDictionary *after=nabuInspectSignature(temp);
  if([after[@"state"] intValue]!=NabuSignatureValid||![after[@"entitlements"] isEqual:ent])result=EINVAL;
 }
 if(!result&&(chown(temp.fileSystemRepresentation,st.st_uid,st.st_gid)||chmod(temp.fileSystemRepresentation,st.st_mode&07777)))result=errno;
 if(!result&&backup.length&&![fm copyItemAtPath:path toPath:backup error:&error])result=EIO;
 if(!result&&rename(temp.fileSystemRepresentation,path.fileSystemRepresentation))result=errno;
 if(result)[fm removeItemAtPath:temp error:nil];
 fprintf(stderr,"Nabu signature: state=%d result=%d preserved_keys=%lu path=%s\n",state,result,(unsigned long)ent.count,path.fileSystemRepresentation);
 return result;
}
static int nabuNormalizeBundle(NSString *root,NSString *backupRoot) {
 NSFileManager *fm=NSFileManager.defaultManager;unsigned examined=0,repaired=0,unsupported=0;
 NSMutableArray<NSString *> *paths=[NSMutableArray new];
 for(NSString *relative in [fm enumeratorAtPath:root]) {
  NSString *p=[root stringByAppendingPathComponent:relative];struct stat st;
  if(lstat(p.fileSystemRepresentation,&st)||!S_ISREG(st.st_mode))continue;
  int fd=open(p.fileSystemRepresentation,O_RDONLY);if(fd<0)continue;uint32_t magic=0;ssize_t got=read(fd,&magic,4);close(fd);
  if(got==4&&nabuMachMagic(magic))[paths addObject:relative];
 }
 for(NSString *relative in paths) {@autoreleasepool {
  NSString *p=[root stringByAppendingPathComponent:relative];NSDictionary *inspection=nabuInspectSignature(p);int state=[inspection[@"state"] intValue];examined++;
  if(state==NabuSignatureValid)continue;
  if(state==NabuSignatureUnsupported){unsupported++;fprintf(stderr,"Nabu signature: skipped %s: %s\n",p.fileSystemRepresentation,[inspection[@"reason"] UTF8String]);continue;}
  NSString *backup=backupRoot?[backupRoot stringByAppendingPathComponent:relative]:nil;
  if(backup&&![fm createDirectoryAtPath:backup.stringByDeletingLastPathComponent withIntermediateDirectories:YES attributes:nil error:nil])return EIO;
  NSBundle *bundle=[NSBundle bundleWithPath:p.stringByDeletingLastPathComponent];
  NSString *identifier=[bundle.executablePath isEqual:p]?bundle.bundleIdentifier:nil;
  int error=nabuNormalizeSignature(p,identifier,backup);if(error)return error;repaired++;
 }}
 printf("Nabu signature bundle: examined=%u repaired=%u unsupported=%u\n",examined,repaired,unsupported);return 0;
}
