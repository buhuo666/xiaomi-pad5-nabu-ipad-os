// Metal ABI interoperability: retain the original native library/function metadata
// while the existing bridge remains responsible for GPU translation and execution.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <objc/runtime.h>
#import <objc/message.h>
#include <dlfcn.h>
#include <pthread.h>
static char nativeLibraryKey,nativeFunctionKey;
static char nativeReflectionCompilerKey;
static _Thread_local unsigned nativeCompilerScope;
static id (*originalDeviceCompiler)(id,SEL);
@interface NSObject (NabuNativeReflectionCompiler)
- (instancetype)initWithTargetData:(dispatch_data_t)data cacheUUID:(const void *)uuid pluginPath:(NSString *)path device:(id)device compilerFlags:(NSUInteger)flags;
- (NSData *)libraryDataContents;
@end
static id metadataCompiler(id self,SEL sel){
 if(!nativeCompilerScope)return originalDeviceCompiler(self,sel);
 @synchronized(self){
  id compiler=objc_getAssociatedObject(self,&nativeReflectionCompilerKey);
  if(!compiler){
   // The OS's built-in frontend registration supplies AIR reflection without
   // registering any Apple GPU target. It is used only for metadata and source;
   // pipeline translation and execution remain on metal2vulkan/Turnip.
   unsigned char identity[32]={0};const char scope[]="Nabu AIR reflection 20F66";
   memcpy(identity,scope,sizeof scope);
   compiler=[[objc_getClass("MTLCompiler") alloc] initWithTargetData:dispatch_data_empty cacheUUID:identity pluginPath:@"simulatorDummyPlugin" device:self compilerFlags:0];
   if(compiler)objc_setAssociatedObject(self,&nativeReflectionCompilerKey,compiler,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
  }
  return compiler;
 }
}
static id (*libraryDataOriginal)(id,SEL,dispatch_data_t,NSError **) __attribute__((ns_returns_retained));
static id (*libraryFileOriginal)(id,SEL,NSString *,NSError **) __attribute__((ns_returns_retained));
static id (*functionOriginal)(id,SEL,NSString *) __attribute__((ns_returns_retained));
static id (*functionConstantsOriginal)(id,SEL,NSString *,MTLFunctionConstantValues *,MTLFunctionOptions,NSError **) __attribute__((ns_returns_retained));
static id (*functionDescriptorOriginal)(id,SEL,MTLFunctionDescriptor *,NSError **) __attribute__((ns_returns_retained));
static id (*nativeDataFactory)(id,SEL,dispatch_data_t,NSError **) __attribute__((ns_returns_retained));
static id (*nativeFileFactory)(id,SEL,NSString *,NSError **) __attribute__((ns_returns_retained));
static id (*nativeSourceFactory)(id,SEL,NSString *,MTLCompileOptions *,NSError **) __attribute__((ns_returns_retained));
extern id nabuImportNativeDescriptorFunction(id native,MTLFunctionOptions options,NSError **error) __attribute__((ns_returns_retained));
typedef id (*NativeFunctionFactory)(id,SEL,NSString *) __attribute__((ns_returns_retained));
typedef id (*NativeSpecializedFactory)(id,SEL,NSString *,MTLFunctionConstantValues *,NSError **) __attribute__((ns_returns_retained));
static void attachFunction(id function,id library,NSString *name,MTLFunctionConstantValues *values){
 if(!function||objc_getAssociatedObject(function,&nativeFunctionKey))return;
 id native=objc_getAssociatedObject(library,&nativeLibraryKey);if(!native)return;
 NSError *error=nil;id backing;
 if(values)backing=((NativeSpecializedFactory)objc_msgSend)(native,sel_registerName("newFunctionWithName:constantValues:error:"),name,values,&error);
 else backing=((NativeFunctionFactory)objc_msgSend)(native,sel_registerName("newFunctionWithName:"),name);
 if(backing){objc_setAssociatedObject(function,&nativeFunctionKey,backing,OBJC_ASSOCIATION_RETAIN_NONATOMIC);NSLog(@"NABU METAL CONTRACT: function metadata %@ specialized=%d",name,values!=nil);}
 else NSLog(@"NABU METAL CONTRACT: native function metadata unavailable %@ error=%@",name,error);
}
static id libraryData(id self,SEL sel,dispatch_data_t data,NSError **error) __attribute__((ns_returns_retained));
static id libraryData(id self,SEL sel,dispatch_data_t data,NSError **error){
 id library=libraryDataOriginal(self,sel,data,error);if(!library)return nil;
 NSError *metadataError=nil;id backing=nativeDataFactory(self,sel,data,&metadataError);
 if(backing)objc_setAssociatedObject(library,&nativeLibraryKey,backing,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
 NSLog(@"NABU METAL CONTRACT: data library native=%@ error=%@",backing?NSStringFromClass([backing class]):nil,metadataError);return library;
}
static id libraryFile(id self,SEL sel,NSString *path,NSError **error) __attribute__((ns_returns_retained));
static id libraryFile(id self,SEL sel,NSString *path,NSError **error){
 id library=libraryFileOriginal(self,sel,path,error);if(!library)return nil;
 NSError *metadataError=nil;id backing=nativeFileFactory(self,sel,path,&metadataError);
 if(backing)objc_setAssociatedObject(library,&nativeLibraryKey,backing,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
 NSLog(@"NABU METAL CONTRACT: file library native=%@ error=%@",backing?NSStringFromClass([backing class]):nil,metadataError);return library;
}
static id librarySource(id self,SEL sel,NSString *source,MTLCompileOptions *options,NSError **error) __attribute__((ns_returns_retained));
static id librarySource(id self,SEL sel,NSString *source,MTLCompileOptions *options,NSError **error){
 id native=nil;
 nativeCompilerScope++;
 @try{native=nativeSourceFactory(self,sel,source,options,error);}
 @finally{nativeCompilerScope--;}
 if(!native)return nil;
 // Use the original compiler's complete library archive, preserving compile
 // options, constants and reflection. The existing backend compiles its AIR.
 NSData *bytes=[native libraryDataContents];
 dispatch_data_t data=dispatch_data_create(bytes.bytes,bytes.length,nil,DISPATCH_DATA_DESTRUCTOR_DEFAULT);
 id library=libraryDataOriginal(self,@selector(newLibraryWithData:error:),data,error);
 if(library)objc_setAssociatedObject(library,&nativeLibraryKey,native,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
 NSLog(@"NABU METAL CONTRACT: native source library bytes=%lu imported=%d",(unsigned long)bytes.length,library!=nil);
 return library;
}
static id function(id self,SEL sel,NSString *name) __attribute__((ns_returns_retained));
static id function(id self,SEL sel,NSString *name){id f=functionOriginal(self,sel,name);attachFunction(f,self,name,nil);return f;}
static id functionConstants(id self,SEL sel,NSString *name,MTLFunctionConstantValues *values,MTLFunctionOptions options,NSError **error) __attribute__((ns_returns_retained));
static id functionConstants(id self,SEL sel,NSString *name,MTLFunctionConstantValues *values,MTLFunctionOptions options,NSError **error){
 // 20F66 _MTLLibrary at 0x181a201f8 returns the ordinary function before
 // examining values when native metadata says no constants are needed.
 // CoreImage relies on this ordering and passes an empty NSDictionary for
 // portrait kernels. Preserve real specialization and options otherwise.
 if(options==MTLFunctionOptionNone){
  id nativeLibrary=objc_getAssociatedObject(self,&nativeLibraryKey);
  id native=nativeLibrary?((NativeFunctionFactory)objc_msgSend)(nativeLibrary,sel_registerName("newFunctionWithName:"),name):nil;
  if(native&&!((BOOL(*)(id,SEL))objc_msgSend)(native,sel_registerName("needsFunctionConstantValues"))){
   id f=functionOriginal(self,sel_registerName("newFunctionWithName:"),name);
   if(f){
    objc_setAssociatedObject(f,&nativeFunctionKey,native,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    if(error)*error=nil;
    NSLog(@"NABU METAL CONTRACT: native metadata requires no constants for %@",name);
    return f;
   }
  }
 }
 // Native bool3 constants are initialized through an AIR global constructor.
 // The original specializer folds it; the retained runtime cannot execute that
 // initializer. Import the genuine specialized AIR, including its metadata.
 id<MTLLibrary> nativeLibrary=objc_getAssociatedObject(self,&nativeLibraryKey);
 id<MTLFunction> ordinary=[nativeLibrary newFunctionWithName:name];
 for(MTLFunctionConstant *constant in ordinary.functionConstantsDictionary.allValues){
  if(constant.type!=MTLDataTypeBool3)continue;
  id native=nil;nativeCompilerScope++;
  @try{native=[nativeLibrary newFunctionWithName:name constantValues:values error:error];}
  @finally{nativeCompilerScope--;}
  return native?nabuImportNativeDescriptorFunction(native,options,error):nil;
 }
 id f=functionConstantsOriginal(self,sel,name,values,options,error);attachFunction(f,self,name,values);return f;
}
static id functionDescriptor(id self,SEL sel,MTLFunctionDescriptor *descriptor,NSError **error) __attribute__((ns_returns_retained));
static id functionDescriptor(id self,SEL sel,MTLFunctionDescriptor *descriptor,NSError **error){
 if(descriptor.specializedName.length){
  id<MTLLibrary> library=objc_getAssociatedObject(self,&nativeLibraryKey);
  // Native compilation applies constants and the symbol rename together. The
  // backend receives that exact AIR and owns all GPU/binary-function options.
  MTLFunctionDescriptor *metadata=[descriptor copy];metadata.options=MTLFunctionOptionNone;
  id native=nil;nativeCompilerScope++;
  @try{native=[library newFunctionWithDescriptor:metadata error:error];}
  @finally{nativeCompilerScope--;}
  if(!native)return nil;
  return nabuImportNativeDescriptorFunction(native,descriptor.options,error);
 }
 id f=functionDescriptorOriginal(self,sel,descriptor,error);attachFunction(f,self,descriptor.name,descriptor.constantValues);return f;
}
static id backingFunction(id self){
 id f=objc_getAssociatedObject(self,&nativeFunctionKey);
 if(!f)[NSException raise:NSInternalInconsistencyException format:@"Metal native function metadata is unavailable for %@",self];
 return f;
}
static void *pointerGetter(id self,SEL sel){return ((void *(*)(id,SEL))objc_msgSend)(backingFunction(self),sel);}
static uint32_t u32Getter(id self,SEL sel){return ((uint32_t(*)(id,SEL))objc_msgSend)(backingFunction(self),sel);}
static uint64_t u64Getter(id self,SEL sel){return ((uint64_t(*)(id,SEL))objc_msgSend)(backingFunction(self),sel);}
static id objectGetter(id self,SEL sel){
 id native=backingFunction(self);
 BOOL stitching=sel==sel_registerName("returnType")||sel==sel_registerName("arguments");
 if(!stitching)return ((id(*)(id,SEL))objc_msgSend)(native,sel);
 nativeCompilerScope++;
 @try{return ((id(*)(id,SEL))objc_msgSend)(native,sel);}
 @finally{nativeCompilerScope--;}
}
void nabuAttachNativeFunctionMetadata(id function,id native){
 if(function&&native)objc_setAssociatedObject(function,&nativeFunctionKey,native,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
}
static void computeAsync(id<MTLDevice> self,SEL sel,MTLComputePipelineDescriptor *descriptor,MTLPipelineOption options,MTLNewComputePipelineStateWithReflectionCompletionHandler completion){
 (void)sel;NSError *error=nil;MTLComputePipelineReflection *reflection=nil;
 id<MTLComputePipelineState> state=[self newComputePipelineStateWithDescriptor:descriptor options:options reflection:&reflection error:&error];
 NSLog(@"NABU METAL CONTRACT: compute descriptor callback pipeline=%@ error=%@",state,error);completion(state,reflection,error);
}
static void computeAsyncSimple(id<MTLDevice> self,SEL sel,MTLComputePipelineDescriptor *descriptor,MTLNewComputePipelineStateCompletionHandler completion){
 (void)sel;NSError *error=nil;id<MTLComputePipelineState> state=[self newComputePipelineStateWithDescriptor:descriptor options:MTLPipelineOptionNone reflection:nil error:&error];completion(state,error);
}
static void metalReplace(Class c,const char *selector,IMP implementation,IMP *original){Method m=class_getInstanceMethod(c,sel_registerName(selector));*original=method_setImplementation(m,implementation);}
static void getter(Class c,const char *selector,IMP implementation,Class native){SEL sel=sel_registerName(selector);Method m=class_getInstanceMethod(native,sel);class_addMethod(c,sel,implementation,method_getTypeEncoding(m));}
void nabuInstallMetalContract(void){
 static pthread_mutex_t lock=PTHREAD_MUTEX_INITIALIZER;static BOOL installed;
 pthread_mutex_lock(&lock);if(installed){pthread_mutex_unlock(&lock);return;}
 Class methods=objc_getClass("NBDeviceMethods"),library=objc_getClass("NBLibrary"),fn=objc_getClass("NBFunction"),base=objc_getClass("_MTLDevice");
 if(!methods||!library||!fn){pthread_mutex_unlock(&lock);NSLog(@"NABU METAL CONTRACT: frontend classes pending");return;}
 nativeDataFactory=(void *)method_getImplementation(class_getInstanceMethod(base,sel_registerName("newLibraryWithData:error:")));
 nativeFileFactory=(void *)method_getImplementation(class_getInstanceMethod(base,sel_registerName("newLibraryWithFile:error:")));
 nativeSourceFactory=(void *)method_getImplementation(class_getInstanceMethod(base,@selector(newLibraryWithSource:options:error:)));
 originalDeviceCompiler=(void *)method_getImplementation(class_getInstanceMethod(base,sel_registerName("compiler")));
 class_addMethod(methods,sel_registerName("compiler"),(IMP)metadataCompiler,"@16@0:8");
 metalReplace(methods,"newLibraryWithData:error:",(IMP)libraryData,(IMP *)&libraryDataOriginal);
 metalReplace(methods,"newLibraryWithFile:error:",(IMP)libraryFile,(IMP *)&libraryFileOriginal);
 class_replaceMethod(methods,@selector(newLibraryWithSource:options:error:),(IMP)librarySource,"@40@0:8@16@24^@32");
 metalReplace(library,"newFunctionWithName:",(IMP)function,(IMP *)&functionOriginal);
 metalReplace(library,"nbFunction:constants:options:error:",(IMP)functionConstants,(IMP *)&functionConstantsOriginal);
 metalReplace(library,"newFunctionWithDescriptor:error:",(IMP)functionDescriptor,(IMP *)&functionDescriptorOriginal);
 Class originalFn=objc_getClass("_MTLFunction"),internalFn=objc_getClass("_MTLFunctionInternal");
 getter(fn,"libraryData",(IMP)pointerGetter,originalFn);
 getter(fn,"functionRef",(IMP)u32Getter,originalFn);
 getter(fn,"bitCodeHash",(IMP)pointerGetter,originalFn);
 getter(fn,"bitCodeFileSize",(IMP)u64Getter,originalFn);
 getter(fn,"bitCodeOffset",(IMP)u64Getter,internalFn);
 getter(fn,"bitcodeData",(IMP)objectGetter,originalFn);
 getter(fn,"functionConstantsDictionary",(IMP)objectGetter,originalFn);
 getter(fn,"functionConstantSpecializationHash",(IMP)pointerGetter,originalFn);
 getter(fn,"importedLibraries",(IMP)objectGetter,originalFn);
 getter(fn,"importedSymbols",(IMP)objectGetter,originalFn);
 getter(fn,"returnType",(IMP)objectGetter,internalFn);
 getter(fn,"arguments",(IMP)objectGetter,internalFn);
 class_addMethod(methods,sel_registerName("newComputePipelineStateWithDescriptor:options:completionHandler:"),(IMP)computeAsync,"v40@0:8@16Q24@?32");
 class_addMethod(methods,sel_registerName("newComputePipelineStateWithDescriptor:completionHandler:"),(IMP)computeAsyncSimple,"v32@0:8@16@?24");
 Class current=objc_getClass("NativeBridgeMetalDevice");
 if(current){class_replaceMethod(current,sel_registerName("newLibraryWithData:error:"),(IMP)libraryData,"@32@0:8@16^@24");class_replaceMethod(current,sel_registerName("newLibraryWithFile:error:"),(IMP)libraryFile,"@32@0:8@16^@24");
 class_replaceMethod(current,@selector(newLibraryWithSource:options:error:),(IMP)librarySource,"@40@0:8@16@24^@32");
 class_addMethod(current,sel_registerName("compiler"),(IMP)metadataCompiler,"@16@0:8");
 class_addMethod(current,sel_registerName("newComputePipelineStateWithDescriptor:options:completionHandler:"),(IMP)computeAsync,"v40@0:8@16Q24@?32");class_addMethod(current,sel_registerName("newComputePipelineStateWithDescriptor:completionHandler:"),(IMP)computeAsyncSimple,"v32@0:8@16@?24");}
 installed=YES;pthread_mutex_unlock(&lock);
 NSLog(@"NABU METAL CONTRACT: native library/function ownership, AIR getters and compute descriptor callbacks installed");
}
