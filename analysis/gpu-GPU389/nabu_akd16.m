/* iPadOS 16.5 (20F66) akd Anisette + APS fast-nil compatibility.
 * Method encodings verified against 20F66 akd & AuthKit metadata in reference/anisette-methods.json
 * and reference/network-methods.json. Uses raw loopback TCP socket to 127.0.0.1:6969 to avoid
 * NSURLSession/CFNetwork re-entrancy inside akd. No credentials or headers are logged.
 */
#import <Foundation/Foundation.h>
#include <objc/runtime.h>
#include <objc/message.h>
#include <mach-o/dyld.h>
#include <dlfcn.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <unistd.h>
#include <errno.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <os/log.h>

static NSError *local_error(NSInteger code) {
    return [NSError errorWithDomain:@"org.nabu.Anisette16" code:code userInfo:nil];
}

static NSDictionary *local_get_json(const char *path, int *http_status_out, NSError **error) {
    if (http_status_out) *http_status_out = 0;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) { if (error) *error = local_error(errno); return nil; }
    int yes = 1;
    setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof yes);
    struct timeval tv = {12, 0};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
    struct sockaddr_in addr = {
        .sin_len = sizeof addr,
        .sin_family = AF_INET,
        .sin_port = htons(6969),
        .sin_addr = {.s_addr = htonl(INADDR_LOOPBACK)}
    };
    if (connect(fd, (struct sockaddr *)&addr, sizeof addr) != 0) {
        int e = errno;
        close(fd);
        if (error) *error = local_error(e);
        return nil;
    }
    char req[256];
    int req_len = snprintf(req, sizeof req,
        "GET %s HTTP/1.1\r\nHost: 127.0.0.1:6969\r\nConnection: close\r\n\r\n", path);
    if (req_len <= 0 || (size_t)req_len >= sizeof req) {
        close(fd);
        if (error) *error = local_error(-4);
        return nil;
    }
    size_t sent = 0;
    while (sent < (size_t)req_len) {
        ssize_t n = send(fd, req + sent, (size_t)req_len - sent, 0);
        if (n <= 0) { int e = errno; close(fd); if (error) *error = local_error(e); return nil; }
        sent += (size_t)n;
    }
    char resp[32768];
    size_t used = 0;
    ssize_t n;
    while (used < sizeof(resp) - 1 && (n = recv(fd, resp + used, sizeof(resp) - 1 - used, 0)) > 0) {
        used += (size_t)n;
    }
    close(fd);
    resp[used] = '\0';
    int status = 0;
    sscanf(resp, "HTTP/%*s %d", &status);
    if (http_status_out) *http_status_out = status;
    char *body = strstr(resp, "\r\n\r\n");
    if (status != 200 || !body) {
        if (error) *error = local_error(status ? status : -1);
        return nil;
    }
    body += 4;
    NSData *json = [NSData dataWithBytes:body length:used - (size_t)(body - resp)];
    id obj = [NSJSONSerialization JSONObjectWithData:json options:0 error:error];
    if (![obj isKindOfClass:NSDictionary.class]) {
        if (error && !*error) *error = local_error(-2);
        return nil;
    }
    return (NSDictionary *)obj;
}

static NSDictionary *local_headers(NSError **error) {
    NSDictionary *obj = local_get_json("/v1/headers", NULL, error);
    if (!obj ||
        ![obj[@"X-Apple-I-MD-M"] isKindOfClass:NSString.class] || ![obj[@"X-Apple-I-MD-M"] length] ||
        ![obj[@"X-Apple-I-MD"] isKindOfClass:NSString.class] || ![obj[@"X-Apple-I-MD"] length]) {
        if (error && !*error) *error = local_error(-2);
        return nil;
    }
    return obj;
}

static id build_anisette_data(NSDictionary *h) {
    Class cls = objc_getClass("AKAnisetteData");
    if (!cls || !h) return nil;
    id data = [[cls alloc] init];
    if (!data) return nil;
    ((void(*)(id, SEL, id))objc_msgSend)(data, sel_registerName("setMachineID:"), h[@"X-Apple-I-MD-M"]);
    ((void(*)(id, SEL, id))objc_msgSend)(data, sel_registerName("setOneTimePassword:"), h[@"X-Apple-I-MD"]);
    NSString *rinfo = [h[@"X-Apple-I-MD-RINFO"] isKindOfClass:NSString.class] ? h[@"X-Apple-I-MD-RINFO"] : @"17106176";
    ((void(*)(id, SEL, uint64_t))objc_msgSend)(data, sel_registerName("setRoutingInfo:"), strtoull(rinfo.UTF8String, NULL, 10));
    return data;
}

static id build_attestation_data(NSDictionary *h) {
    Class cls = objc_getClass("AKAttestationData");
    if (!cls || !h) return nil;
    NSMutableDictionary *d = [NSMutableDictionary dictionary];
    for (NSString *k in @[@"X-Apple-I-MD", @"X-Apple-I-MD-M", @"X-Apple-I-MD-RINFO", @"X-Apple-I-MD-LU"]) {
        if ([h[k] isKindOfClass:NSString.class] && [h[k] length] > 0) d[k] = h[k];
    }
    return ((id(*)(id, SEL, id))objc_msgSend)([cls alloc], sel_registerName("initWithDictionary:"), d);
}

static id sync_anisette(NSError **error) {
    NSError *e = nil;
    NSDictionary *h = local_headers(&e);
    id data = h ? build_anisette_data(h) : nil;
    if (h && !data) e = local_error(-3);
    if (error) *error = e;
    os_log(OS_LOG_DEFAULT, "NABU AKD16 anisette success=%{public}d error=%{public}ld", data != nil, (long)e.code);
    return data;
}

static void async_anisette(void(^completion)(id, NSError *)) {
    if (!completion) return;
    void (^cb)(id, NSError *) = [completion copy];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        @autoreleasepool {
            NSError *e = nil;
            id data = sync_anisette(&e);
            cb(data, e);
        }
    });
}

static void async_bool_ok(void(^completion)(BOOL, NSError *)) {
    if (!completion) return;
    void (^cb)(BOOL, NSError *) = [completion copy];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        @autoreleasepool {
            NSError *e = nil;
            BOOL ok = local_headers(&e) != nil;
            os_log(OS_LOG_DEFAULT, "NABU AKD16 provision success=%{public}d error=%{public}ld", ok, (long)e.code);
            cb(ok, e);
        }
    });
}

static void async_attestation(void(^completion)(id, NSError *)) {
    if (!completion) return;
    void (^cb)(id, NSError *) = [completion copy];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        @autoreleasepool {
            NSError *e = nil;
            NSDictionary *h = local_headers(&e);
            id att = h ? build_attestation_data(h) : nil;
            os_log(OS_LOG_DEFAULT, "NABU AKD16 attestation success=%{public}d error=%{public}ld", att != nil, (long)e.code);
            cb(att, e);
        }
    });
}

/* AKNativeAnisetteService */
static void hook_nat_fetch(id self, SEL cmd, BOOL prov, void(^comp)(id, NSError *)) { (void)self; (void)cmd; (void)prov; async_anisette(comp); }
static void hook_nat_prov(id self, SEL cmd, void(^comp)(BOOL, NSError *)) { (void)self; (void)cmd; async_bool_ok(comp); }
static void hook_nat_sync(id self, SEL cmd, id sim, void(^comp)(BOOL, NSError *)) { (void)self; (void)cmd; (void)sim; async_bool_ok(comp); }
static void hook_nat_legacy(id self, SEL cmd, id dsid, void(^comp)(id, NSError *)) { (void)self; (void)cmd; (void)dsid; async_anisette(comp); }
static void hook_nat_att(id self, SEL cmd, id req, void(^comp)(id, NSError *)) { (void)self; (void)cmd; (void)req; async_attestation(comp); }
static id hook_nat_unsafe_dsid(id self, SEL cmd, uint64_t dsid, NSError **err) { (void)self; (void)cmd; (void)dsid; return sync_anisette(err); }

/* AKAnisetteProvisioningService */
static void hook_svc_fetch_dev(id self, SEL cmd, BOOL prov, id dev, void(^comp)(id, NSError *)) { (void)self; (void)cmd; (void)prov; (void)dev; async_anisette(comp); }
static void hook_svc_prov_dev(id self, SEL cmd, id dev, void(^comp)(BOOL, NSError *)) { (void)self; (void)cmd; (void)dev; async_bool_ok(comp); }
static void hook_svc_sync_dev(id self, SEL cmd, id sim, id dev, void(^comp)(BOOL, NSError *)) { (void)self; (void)cmd; (void)sim; (void)dev; async_bool_ok(comp); }
static void hook_svc_legacy_dev(id self, SEL cmd, id dsid, id dev, void(^comp)(id, NSError *)) { (void)self; (void)cmd; (void)dsid; (void)dev; async_anisette(comp); }
static void hook_svc_att_dev(id self, SEL cmd, id dev, id req, void(^comp)(id, NSError *)) { (void)self; (void)cmd; (void)dev; (void)req; async_attestation(comp); }
static id hook_svc_sync_data_dev(id self, SEL cmd, id dev, BOOL prov) { (void)self; (void)cmd; (void)dev; (void)prov; return sync_anisette(NULL); }

/* AKAnisetteProvisioningController */
static id hook_apc_data_err(id self, SEL cmd, NSError **err) { (void)self; (void)cmd; return sync_anisette(err); }
static id hook_apc_fetch_err(id self, SEL cmd, BOOL prov, NSError **err) { (void)self; (void)cmd; (void)prov; return sync_anisette(err); }
static id hook_apc_req_err(id self, SEL cmd, id req, NSError **err) { (void)self; (void)cmd; (void)req; return sync_anisette(err); }
static void hook_apc_data_comp(id self, SEL cmd, void(^comp)(id, NSError *)) { (void)self; (void)cmd; async_anisette(comp); }
static void hook_apc_fetch_comp(id self, SEL cmd, BOOL prov, void(^comp)(id, NSError *)) { (void)self; (void)cmd; (void)prov; async_anisette(comp); }
static void hook_apc_req_comp(id self, SEL cmd, id req, void(^comp)(id, NSError *)) { (void)self; (void)cmd; (void)req; async_anisette(comp); }
static void hook_apc_prov_comp(id self, SEL cmd, void(^comp)(BOOL, NSError *)) { (void)self; (void)cmd; async_bool_ok(comp); }
static void hook_apc_sync_comp(id self, SEL cmd, id sim, void(^comp)(BOOL, NSError *)) { (void)self; (void)cmd; (void)sim; async_bool_ok(comp); }

/* NSMutableURLRequest ak_addAnisetteHeaders */
static void hook_req_add_anisette(NSMutableURLRequest *self, SEL cmd) {
    (void)cmd;
    NSError *e = nil;
    NSDictionary *h = local_headers(&e);
    for (NSString *k in h) {
        if ([h[k] isKindOfClass:NSString.class] && [h[k] length] > 0) {
            [self setValue:h[k] forHTTPHeaderField:k];
        }
    }
}

/* AKAppleIDPushHelperService _publicAPSToken fast-nil guard (avoids 30s APSTokenPopulate wait) */
static NSData *(*orig_public_aps_token)(id, SEL);
static _Thread_local int in_aps_probe = 0;
static NSData *hook_public_aps_token(id self, SEL cmd) {
    if (in_aps_probe || !self) return orig_public_aps_token ? orig_public_aps_token(self, cmd) : nil;
    Class cls = object_getClass(self);
    Ivar q_ivar = class_getInstanceVariable(cls, "_pushServiceQueue");
    Ivar c_ivar = class_getInstanceVariable(cls, "_apsConnection");
    if (!q_ivar || !c_ivar) return orig_public_aps_token ? orig_public_aps_token(self, cmd) : nil;
    dispatch_queue_t q = (dispatch_queue_t)object_getIvar(self, q_ivar);
    if (!q) return orig_public_aps_token ? orig_public_aps_token(self, cmd) : nil;
    __block BOOL has_tok = NO;
    SEL pub_sel = sel_registerName("publicToken");
    in_aps_probe++;
    const char *cur_lbl = dispatch_queue_get_label(DISPATCH_CURRENT_QUEUE_LABEL);
    const char *q_lbl = dispatch_queue_get_label(q);
    void (^check)(void) = ^{
        id conn = object_getIvar(self, c_ivar);
        if (conn && [conn respondsToSelector:pub_sel]) {
            NSData *tok = ((NSData *(*)(id, SEL))objc_msgSend)(conn, pub_sel);
            has_tok = (tok != nil);
        }
    };
    if (cur_lbl && q_lbl && q_lbl[0] && strcmp(cur_lbl, q_lbl) == 0) check();
    else dispatch_sync(q, check);
    in_aps_probe--;
    if (has_tok && orig_public_aps_token) return orig_public_aps_token(self, cmd);
    os_log(OS_LOG_DEFAULT, "NABU AKD16 aps-token fast-nil=1");
    return nil;
}

/* +[AKAppleIDCodeGenerator generateLoginCode:] -> local /v1/login_code with fallback */
static NSNumber *(*orig_generate_login_code)(id, SEL, NSError **);
static NSNumber *hook_generate_login_code(id self, SEL cmd, NSError **error) {
    int status = 0;
    NSError *e = nil;
    NSDictionary *obj = local_get_json("/v1/login_code", &status, &e);
    id raw = obj ? obj[@"code"] : nil;
    NSNumber *res = nil;
    if ([raw isKindOfClass:NSNumber.class]) {
        unsigned long v = [raw unsignedLongValue];
        if (v <= 999999UL) res = @((uint32_t)v);
    } else if ([raw isKindOfClass:NSString.class] && [raw length] > 0) {
        char *endp = NULL;
        unsigned long v = strtoul([(NSString *)raw UTF8String], &endp, 10);
        if (endp && *endp == '\0' && v <= 999999UL) res = @((uint32_t)v);
    }
    os_log(OS_LOG_DEFAULT, "NABU AKD16 login_code success=%{public}d http=%{public}d err=%{public}ld",
           res != nil, status, (long)e.code);
    if (res) {
        if (error) *error = nil;
        return res;
    }
    if (orig_generate_login_code) {
        return orig_generate_login_code(self, cmd, error);
    }
    if (error) *error = e ? e : local_error(-5);
    return nil;
}

static unsigned replace_method(const char *cls_name, const char *sel_name, IMP imp, IMP *orig_out) {
    Class cls = objc_getClass(cls_name);
    if (!cls) return 0;
    Method m = class_getInstanceMethod(cls, sel_registerName(sel_name));
    if (!m) return 0;
    IMP prev = method_setImplementation(m, imp);
    if (orig_out) *orig_out = prev;
    return 1;
}

static unsigned replace_class_method(const char *cls_name, const char *sel_name, IMP imp, IMP *orig_out) {
    Class cls = objc_getClass(cls_name);
    if (!cls) return 0;
    Method m = class_getClassMethod(cls, sel_registerName(sel_name));
    if (!m) return 0;
    IMP prev = method_setImplementation(m, imp);
    if (orig_out) *orig_out = prev;
    return 1;
}

static atomic_bool g_installed = false;
static void install_akd_hooks(void) {
    if (!objc_getClass("AKNativeAnisetteService")) return;
    if (atomic_exchange(&g_installed, true)) return;
    unsigned n = 0;
    /* AKNativeAnisetteService (7) */
    n += replace_method("AKNativeAnisetteService", "fetchAnisetteDataAndProvisionIfNecessary:withCompletion:", (IMP)hook_nat_fetch, NULL);
    n += replace_method("AKNativeAnisetteService", "provisionAnisetteWithCompletion:", (IMP)hook_nat_prov, NULL);
    n += replace_method("AKNativeAnisetteService", "syncAnisetteWithSIMData:completion:", (IMP)hook_nat_sync, NULL);
    n += replace_method("AKNativeAnisetteService", "legacyAnisetteDataForDSID:withCompletion:", (IMP)hook_nat_legacy, NULL);
    n += replace_method("AKNativeAnisetteService", "fetchPeerAttestationDataForRequest:completion:", (IMP)hook_nat_att, NULL);
    n += replace_method("AKNativeAnisetteService", "_unsafe_anisetteDataWithRoutingInfoForDSID:withError:", (IMP)hook_nat_unsafe_dsid, NULL);
    n += replace_method("AKNativeAnisetteService", "_unsafe_anisetteDataForDSID:withError:", (IMP)hook_nat_unsafe_dsid, NULL);
    /* AKAnisetteProvisioningService (7) */
    n += replace_method("AKAnisetteProvisioningService", "fetchAnisetteDataAndProvisionIfNecessary:device:completion:", (IMP)hook_svc_fetch_dev, NULL);
    n += replace_method("AKAnisetteProvisioningService", "_fetchAnisetteDataAndProvisionIfNecessary:device:completion:", (IMP)hook_svc_fetch_dev, NULL);
    n += replace_method("AKAnisetteProvisioningService", "provisionAnisetteForDevice:completion:", (IMP)hook_svc_prov_dev, NULL);
    n += replace_method("AKAnisetteProvisioningService", "syncAnisetteWithSIMData:device:completion:", (IMP)hook_svc_sync_dev, NULL);
    n += replace_method("AKAnisetteProvisioningService", "legacyAnisetteDataForDSID:device:completion:", (IMP)hook_svc_legacy_dev, NULL);
    n += replace_method("AKAnisetteProvisioningService", "attestationDataForDevice:withRequest:completion:", (IMP)hook_svc_att_dev, NULL);
    n += replace_method("AKAnisetteProvisioningService", "anisetteDataForDevice:provisionIfNecessary:", (IMP)hook_svc_sync_data_dev, NULL);
    /* AKAnisetteProvisioningController (9) */
    n += replace_method("AKAnisetteProvisioningController", "anisetteDataWithError:", (IMP)hook_apc_data_err, NULL);
    n += replace_method("AKAnisetteProvisioningController", "anisetteDataWithCompletion:", (IMP)hook_apc_data_comp, NULL);
    n += replace_method("AKAnisetteProvisioningController", "anisetteDataForURLRequest:error:", (IMP)hook_apc_req_err, NULL);
    n += replace_method("AKAnisetteProvisioningController", "anisetteDataForURLRequest:completion:", (IMP)hook_apc_req_comp, NULL);
    n += replace_method("AKAnisetteProvisioningController", "fetchAnisetteDataAndProvisionIfNecessary:error:", (IMP)hook_apc_fetch_err, NULL);
    n += replace_method("AKAnisetteProvisioningController", "fetchAnisetteDataAndProvisionIfNecessary:withCompletion:", (IMP)hook_apc_fetch_comp, NULL);
    n += replace_method("AKAnisetteProvisioningController", "legacyAnisetteDataForDSID:withCompletion:", (IMP)hook_apc_req_comp, NULL);
    n += replace_method("AKAnisetteProvisioningController", "syncWithSIMData:completion:", (IMP)hook_apc_sync_comp, NULL);
    n += replace_method("AKAnisetteProvisioningController", "provisionWithCompletion:", (IMP)hook_apc_prov_comp, NULL);
    /* NSMutableURLRequest (1) */
    n += replace_method("NSMutableURLRequest", "ak_addAnisetteHeaders", (IMP)hook_req_add_anisette, NULL);
    /* AKAppleIDPushHelperService (1) */
    n += replace_method("AKAppleIDPushHelperService", "_publicAPSToken", (IMP)hook_public_aps_token, (IMP *)&orig_public_aps_token);
    /* AKAppleIDCodeGenerator (1) */
    n += replace_class_method("AKAppleIDCodeGenerator", "generateLoginCode:", (IMP)hook_generate_login_code, (IMP *)&orig_generate_login_code);
    os_log(OS_LOG_DEFAULT, "NABU AKD16 installed=%{public}u revision=3", n);
}

static void on_image_added(const struct mach_header *hdr, intptr_t slide) {
    (void)hdr; (void)slide;
    install_akd_hooks();
}

__attribute__((constructor)) static void initialize(void) {
    if (strcmp(getprogname(), "akd") != 0) return;
    _dyld_register_func_for_add_image(on_image_added);
    install_akd_hooks();
}
