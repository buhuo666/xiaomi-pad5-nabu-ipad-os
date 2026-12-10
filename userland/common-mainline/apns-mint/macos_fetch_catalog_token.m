#import <Foundation/Foundation.h>
#include <dlfcn.h>
#include <objc/message.h>
#include <objc/runtime.h>
#include <stdio.h>

int main(void) {
    @autoreleasepool {
        void *h = dlopen("/System/Library/PrivateFrameworks/AppleMediaServices.framework/AppleMediaServices", RTLD_NOW | RTLD_GLOBAL);
        if (!h) { fprintf(stderr, "dlopen failed: %s\n", dlerror()); return 1; }
        Class bagCls = objc_getClass("AMSBag");
        Class mtsCls = objc_getClass("AMSMediaTokenService");
        if (!bagCls || !mtsCls) { fprintf(stderr, "missing classes\n"); return 2; }
        id bag = ((id(*)(id, SEL, id, id))objc_msgSend)((id)bagCls, sel_registerName("bagForProfile:profileVersion:"), @"AppStore", @"1");
        id mts = ((id(*)(id, SEL, id, id))objc_msgSend)((id)[mtsCls alloc], sel_registerName("initWithClientIdentifier:bag:"), @"appstore", bag);
        if ([mts respondsToSelector:sel_registerName("setClientVersion:")]) {
            ((void(*)(id, SEL, id))objc_msgSend)(mts, sel_registerName("setClientVersion:"), @"1");
        }
        id promise = ((id(*)(id, SEL))objc_msgSend)(mts, sel_registerName("fetchMediaToken"));
        dispatch_semaphore_t sem = dispatch_semaphore_create(0);
        __block NSString *tokStr = nil;
        __block NSError *errOut = nil;
        void (^cb)(id, id) = ^(id res, id err) {
            if (res && [res respondsToSelector:sel_registerName("tokenString")]) {
                tokStr = ((id(*)(id, SEL))objc_msgSend)(res, sel_registerName("tokenString"));
            }
            if ([err isKindOfClass:NSError.class]) errOut = err;
            dispatch_semaphore_signal(sem);
        };
        ((void(*)(id, SEL, id))objc_msgSend)(promise, sel_registerName("addFinishBlock:"), cb);
        dispatch_semaphore_wait(sem, dispatch_time(DISPATCH_TIME_NOW, 15LL * NSEC_PER_SEC));
        if (tokStr.length > 0) {
            printf("TOKEN_OK len=%lu\n%s\n", (unsigned long)tokStr.length, tokStr.UTF8String);
            return 0;
        }
        fprintf(stderr, "TOKEN_FAIL err=%s\n", errOut ? [[errOut description] UTF8String] : "(timeout/nil)");
        return 3;
    }
}
