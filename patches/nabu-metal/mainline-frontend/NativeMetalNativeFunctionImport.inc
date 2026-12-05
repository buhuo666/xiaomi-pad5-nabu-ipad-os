// Import a function produced by the target OS's real compiler/linker.
// Preserve the exact emitted AIR and native metadata; no shader name or output
// substitution, nor synthetic composition of an image-filter graph.
extern "C" void nabuAttachNativeFunctionMetadata(id function,id native);
static NBFunction *nabuImportNativeFunctionOptions(id function,MTLFunctionOptions options){
 if([function isKindOfClass:[NBFunction class]])return function;
 Class native=objc_getClass("_MTLFunction");
 if(!function||!native||![function isKindOfClass:native])return nil;
 id data=((id(*)(id,SEL))objc_msgSend)(function,sel_registerName("bitcodeData"));
 const void *bytes=nullptr;size_t length=0;dispatch_data_t mapped=nil;
 if([data isKindOfClass:[NSData class]]){bytes=[(NSData *)data bytes];length=[(NSData *)data length];}
 else if(data&&strstr(object_getClassName(data),"dispatch_data"))mapped=dispatch_data_create_map((dispatch_data_t)data,&bytes,&length);
 NSString *name=((id(*)(id,SEL))objc_msgSend)(function,sel_registerName("name"));
 NBLOG(@"native-metal: native function import name=%@ data=%@ bytes=%zu",name,data?NSStringFromClass([data class]):nil,length);
 if(!bytes||!length||!name.length)return nil;
 const uint64_t began=nowUs();
 NmbLibrary *library=nmb_library_new(gDevice,bytes,length,true);gTimeLibrary.add(began);(void)mapped;
 if(!library){NBLOG(@"native-metal: native AIR import refused %@",lastError());return nil;}
 NmbFunction *handle=options?nmb_function_new_descriptor(library,name.UTF8String,nullptr,0,false,options):nmb_function_new(library,name.UTF8String);nmb_library_release(library);
 if(!handle){NBLOG(@"native-metal: native AIR function refused %@",lastError());return nil;}
 NBFunction *wrapped=[NBFunction new];wrapped.handle=handle;wrapped.name=name;wrapped.functionType=(MTLFunctionType)nmb_function_type(handle);
 nabuAttachNativeFunctionMetadata(wrapped,function);return wrapped;
}
static NBFunction *nabuImportNativeFunction(id function){return nabuImportNativeFunctionOptions(function,MTLFunctionOptionNone);}
extern "C" id nabuImportNativeDescriptorFunction(id native,MTLFunctionOptions options,NSError **error) __attribute__((ns_returns_retained));
id nabuImportNativeDescriptorFunction(id native,MTLFunctionOptions options,NSError **error){
 NBFunction *function=nabuImportNativeFunctionOptions(native,options);
 if(error)*error=function?nil:nbError([NSString stringWithFormat:@"native descriptor AIR import: %@",lastError()]);
 return function;
}
