/* iPadOS 16.5 (20F66) App Store AMSAnisette V1+V1.5 & ProvisionTask loopback relay.
 * Strictly for Store account authentication (auth.itunes.apple.com) via 127.0.0.1:6969.
 * Uses raw loopback POSIX TCP sockets to avoid NSURLSession/CFNetwork re-entrancy.
 * No credentials, tokens, MID/OTP values, or account identifiers are logged.
 */
#import <Foundation/Foundation.h>
#include <objc/runtime.h>
#include <objc/message.h>
#include <mach-o/dyld.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <unistd.h>
#include <errno.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <os/log.h>

static NSData *loopback_http(const char *method, const char *path, const char *content_type, NSData *body, long *status_out) {
    if (status_out) *status_out = 0;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return nil;
    int yes = 1;
    setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof yes);
    struct timeval tv = {15, 0};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
    struct sockaddr_in addr = {
        .sin_len = sizeof addr,
        .sin_family = AF_INET,
        .sin_port = htons(6969),
        .sin_addr = {.s_addr = htonl(INADDR_LOOPBACK)}
    };
    if (connect(fd, (struct sockaddr *)&addr, sizeof addr) != 0) {
        close(fd);
        return nil;
    }
    NSMutableData *req = [NSMutableData data];
    NSString *hdr = [NSString stringWithFormat:
        @"%s %s HTTP/1.1\r\nHost: 127.0.0.1:6969\r\nConnection: close\r\nContent-Length: %lu\r\n%s%s%s\r\n",
        method, path, (unsigned long)body.length,
        content_type ? "Content-Type: " : "",
        content_type ? content_type : "",
        content_type ? "\r\n" : ""];
    [req appendData:[hdr dataUsingEncoding:NSUTF8StringEncoding]];
    if (body.length > 0) [req appendData:body];
    const uint8_t *p = req.bytes;
    size_t rem = req.length;
    while (rem > 0) {
        ssize_t n = send(fd, p, rem, 0);
        if (n <= 0) { close(fd); return nil; }
        p += n;
        rem -= (size_t)n;
    }
    NSMutableData *resp = [NSMutableData data];
    uint8_t buf[8192];
    ssize_t n;
    while (resp.length < 131072 && (n = recv(fd, buf, sizeof buf, 0)) > 0) {
        [resp appendBytes:buf length:(size_t)n];
    }
    close(fd);
    if (resp.length < 12) return nil;
    const char *rb = (const char *)resp.bytes;
    const char *end = memmem(rb, resp.length, "\r\n\r\n", 4);
    if (!end) return nil;
    int status = 0;
    sscanf(rb, "HTTP/%*s %d", &status);
    if (status_out) *status_out = status;
    size_t body_off = (size_t)((end + 4) - rb);
    if (body_off >= resp.length) return [NSData data];
    return [NSData dataWithBytes:rb + body_off length:resp.length - body_off];
}

static uint64_t extract_dsid(id account) {
    if (!account) return 0;
    for (NSString *selName in @[@"ams_DSID", @"aa_personID", @"dsid"]) {
        SEL s = sel_registerName(selName.UTF8String);
        if ([account respondsToSelector:s]) {
            id v = ((id(*)(id, SEL))objc_msgSend)(account, s);
            if ([v isKindOfClass:NSNumber.class]) {
                uint64_t d = [(NSNumber *)v unsignedLongLongValue];
                if (d > 0) return d;
            } else if ([v isKindOfClass:NSString.class]) {
                uint64_t d = strtoull([(NSString *)v UTF8String], NULL, 10);
                if (d > 0) return d;
            }
        }
    }
    if ([account respondsToSelector:sel_registerName("accountPropertyForKey:")]) {
        for (NSString *k in @[@"dsid", @"personID"]) {
            id v = ((id(*)(id, SEL, id))objc_msgSend)(account, sel_registerName("accountPropertyForKey:"), k);
            if ([v isKindOfClass:NSNumber.class]) {
                uint64_t d = [(NSNumber *)v unsignedLongLongValue];
                if (d > 0) return d;
            } else if ([v isKindOfClass:NSString.class]) {
                uint64_t d = strtoull([(NSString *)v UTF8String], NULL, 10);
                if (d > 0) return d;
            }
        }
    }
    return 0;
}

static NSDictionary *fetch_json_dict(const char *method, const char *path, const char *ctype, NSData *body, long *st_out) {
    long st = 0;
    NSData *d = loopback_http(method, path, ctype, body, &st);
    if (st_out) *st_out = st;
    if (st != 200 || d.length == 0) return nil;
    id obj = [NSJSONSerialization JSONObjectWithData:d options:0 error:nil];
    return [obj isKindOfClass:NSDictionary.class] ? (NSDictionary *)obj : nil;
}

static id (*orig_ams_ihdrs)(id, SEL, id, id, long);
static id hook_ams_ihdrs(id self, SEL cmd, id req, id account, long type) {
    if (type == 2L) {
        long st = 0;
        NSDictionary *h = fetch_json_dict("GET", "/store", NULL, nil, &st);
        if (h && [h[@"X-Apple-AMD"] isKindOfClass:NSString.class] && [h[@"X-Apple-AMD-M"] isKindOfClass:NSString.class]) {
            NSMutableDictionary *out = [NSMutableDictionary dictionary];
            for (NSString *k in @[@"X-Apple-AMD", @"X-Apple-AMD-M", @"X-Apple-AMD-RINFO", @"X-Apple-AMD-LU"]) {
                if ([h[k] isKindOfClass:NSString.class] && [h[k] length] > 0) out[k] = h[k];
            }
            os_log(OS_LOG_DEFAULT, "NABU STORE16 ams-headers type=2 ok=1 status=%{public}ld count=%{public}lu", st, (unsigned long)out.count);
            return out;
        }
        os_log(OS_LOG_DEFAULT, "NABU STORE16 ams-headers type=2 ok=0 status=%{public}ld", st);
    } else if (type == 1L) {
        uint64_t dsid = extract_dsid(account);
        if (dsid == 0ULL || dsid == UINT64_MAX || dsid == (UINT64_MAX - 1ULL)) return @{};
        char path[96];
        snprintf(path, sizeof path, "/md?dsid=%llu", (unsigned long long)dsid);
        long st = 0;
        NSDictionary *h = fetch_json_dict("GET", path, NULL, nil, &st);
        if (st == 200 && h && [h[@"X-Apple-MD"] isKindOfClass:NSString.class] && [h[@"X-Apple-MD-M"] isKindOfClass:NSString.class]) {
            os_log(OS_LOG_DEFAULT, "NABU STORE16 ams-headers type=1 ok=1 status=200");
            return @{@"X-Apple-MD": h[@"X-Apple-MD"], @"X-Apple-MD-M": h[@"X-Apple-MD-M"]};
        }
        if (st == 404) {
            os_log(OS_LOG_DEFAULT, "NABU STORE16 ams-headers type=1 unprovisioned=1 status=404");
            return @{};
        }
        os_log(OS_LOG_DEFAULT, "NABU STORE16 ams-headers type=1 ok=0 status=%{public}ld", st);
    }
    return orig_ams_ihdrs ? orig_ams_ihdrs(self, cmd, req, account, type) : nil;
}

static id (*orig_ams_action)(id, SEL, id, id, id, long, id);
static id hook_ams_action(id self, SEL cmd, id actionName, id actionData, id account, long type, id bag) {
    const char *an = [actionName isKindOfClass:NSString.class] ? [(NSString *)actionName UTF8String] : "nil";
    unsigned long dlen = [actionData isKindOfClass:NSData.class] ? (unsigned long)[(NSData *)actionData length] : 0UL;
    os_log(OS_LOG_DEFAULT, "NABU STORE16 ams-action name=%{public}s type=%{public}ld bytes=%{public}lu", an ?: "nil", type, dlen);
    return orig_ams_action ? orig_ams_action(self, cmd, actionName, actionData, account, type, bag) : nil;
}

static pthread_mutex_t g_reprov_mu = PTHREAD_MUTEX_INITIALIZER;
static int64_t g_last_reprov[4] = {0, 0, 0, 0};

static BOOL trigger_erase(long type, id account, BOOL *limited_out) {
    if (limited_out) *limited_out = NO;
    if (type != 1L && type != 2L) return NO;
    uint64_t dsid = (type == 1L) ? extract_dsid(account) : 0ULL;
    if (type == 1L && (dsid == 0ULL || dsid == UINT64_MAX || dsid == (UINT64_MAX - 1ULL))) return NO;
    int64_t now = (int64_t)time(NULL);
    pthread_mutex_lock(&g_reprov_mu);
    if (g_last_reprov[type] != 0 && now >= g_last_reprov[type] && (now - g_last_reprov[type]) < 15LL) {
        pthread_mutex_unlock(&g_reprov_mu);
        if (limited_out) *limited_out = YES;
        return NO;
    }
    g_last_reprov[type] = now;
    pthread_mutex_unlock(&g_reprov_mu);
    char path[96];
    if (type == 2L) snprintf(path, sizeof path, "/store/erase");
    else snprintf(path, sizeof path, "/md/erase?dsid=%llu", (unsigned long long)dsid);
    long st = 0;
    (void)loopback_http("POST", path, NULL, nil, &st);
    os_log(OS_LOG_DEFAULT, "NABU STORE16 ams-erase type=%{public}ld status=%{public}ld", type, st);
    return st == 200;
}

static id (*orig_ams_erase)(id, SEL, long, id);
static id hook_ams_erase(id self, SEL cmd, long type, id account) {
    if (type == 1L || type == 2L) {
        BOOL limited = NO;
        if (trigger_erase(type, account, &limited)) {
            Class actCls = objc_getClass("AMSURLAction");
            if (actCls) {
                id retry = ((id(*)(id, SEL))objc_msgSend)((id)actCls, sel_registerName("retryAction"));
                if (retry) return retry;
            }
        }
        if (limited) return nil;
    }
    return orig_ams_erase ? orig_ams_erase(self, cmd, type, account) : nil;
}

static id (*orig_ams_sync)(id, SEL, id, long, id, id);
static id hook_ams_sync(id self, SEL cmd, id actionData, long type, id account, id bag) {
    if (type == 1L || type == 2L) {
        BOOL limited = NO;
        if (trigger_erase(type, account, &limited)) {
            Class actCls = objc_getClass("AMSURLAction");
            if (actCls) {
                id retry = ((id(*)(id, SEL))objc_msgSend)((id)actCls, sel_registerName("retryAction"));
                if (retry) return retry;
            }
        }
        if (limited) return nil;
    }
    return orig_ams_sync ? orig_ams_sync(self, cmd, actionData, type, account, bag) : nil;
}

static NSData *(*orig_prov_start)(id, SEL, uint32_t *, NSError *__autoreleasing *);
static NSData *hook_prov_start(id self, SEL cmd, uint32_t *outSessionID, NSError *__autoreleasing *error) {
    long type = [self respondsToSelector:sel_registerName("type")] ? ((long(*)(id, SEL))objc_msgSend)(self, sel_registerName("type")) : 0L;
    id account = [self respondsToSelector:sel_registerName("account")] ? ((id(*)(id, SEL))objc_msgSend)(self, sel_registerName("account")) : nil;
    id dataObj = [self respondsToSelector:sel_registerName("data")] ? ((id(*)(id, SEL))objc_msgSend)(self, sel_registerName("data")) : nil;
    NSData *spim = [dataObj isKindOfClass:NSData.class] ? (NSData *)dataObj : nil;
    uint64_t dsid = (type == 1L) ? extract_dsid(account) : 0ULL;
    BOOL relay = spim.length > 0 && (type == 2L || (type == 1L && dsid > 0ULL && dsid != UINT64_MAX && dsid != (UINT64_MAX - 1ULL)));
    if (!relay) return orig_prov_start ? orig_prov_start(self, cmd, outSessionID, error) : nil;
    char path[96];
    if (type == 2L) snprintf(path, sizeof path, "/store/start");
    else snprintf(path, sizeof path, "/md/start?dsid=%llu", (unsigned long long)dsid);
    long st = 0;
    NSDictionary *d = fetch_json_dict("POST", path, "application/octet-stream", spim, &st);
    uint32_t sid = [d[@"session_id"] isKindOfClass:NSNumber.class] ? [d[@"session_id"] unsignedIntValue] : 0u;
    NSData *cpim = [d[@"cpim"] isKindOfClass:NSString.class]
        ? [[NSData alloc] initWithBase64EncodedString:d[@"cpim"] options:NSDataBase64DecodingIgnoreUnknownCharacters] : nil;
    if (sid > 0u && cpim.length > 0) {
        if (outSessionID) *outSessionID = sid;
        if (error) *error = nil;
        os_log(OS_LOG_DEFAULT, "NABU STORE16 prov-start ok=1 type=%{public}ld cpim=%{public}lu", type, (unsigned long)cpim.length);
        return cpim;
    }
    os_log(OS_LOG_DEFAULT, "NABU STORE16 prov-start ok=0 type=%{public}ld status=%{public}ld", type, st);
    if (error) *error = [NSError errorWithDomain:@"AMSErrorDomain" code:307 userInfo:nil];
    return nil;
}

static BOOL (*orig_prov_finish)(id, SEL, id, uint32_t, NSError *__autoreleasing *);
static BOOL hook_prov_finish(id self, SEL cmd, id result, uint32_t sessionID, NSError *__autoreleasing *error) {
    long type = [self respondsToSelector:sel_registerName("type")] ? ((long(*)(id, SEL))objc_msgSend)(self, sel_registerName("type")) : 0L;
    id account = [self respondsToSelector:sel_registerName("account")] ? ((id(*)(id, SEL))objc_msgSend)(self, sel_registerName("account")) : nil;
    uint64_t dsid = (type == 1L) ? extract_dsid(account) : 0ULL;
    BOOL relay = sessionID > 0u && (type == 2L || (type == 1L && dsid > 0ULL && dsid != UINT64_MAX && dsid != (UINT64_MAX - 1ULL)));
    if (!relay) return orig_prov_finish ? orig_prov_finish(self, cmd, result, sessionID, error) : NO;
    id obj = (result && [result respondsToSelector:sel_registerName("object")])
        ? ((id(*)(id, SEL))objc_msgSend)(result, sel_registerName("object")) : nil;
    NSDictionary *dict = [obj isKindOfClass:NSDictionary.class] ? (NSDictionary *)obj : nil;
    id si = dict[@"settingInfo"];
    id tk = dict[@"transportKey"];
    NSString *siStr = [si isKindOfClass:NSString.class] ? si : ([si isKindOfClass:NSData.class] ? [(NSData *)si base64EncodedStringWithOptions:0] : nil);
    NSString *tkStr = [tk isKindOfClass:NSString.class] ? tk : ([tk isKindOfClass:NSData.class] ? [(NSData *)tk base64EncodedStringWithOptions:0] : nil);
    if (!siStr.length || !tkStr.length) {
        os_log(OS_LOG_DEFAULT, "NABU STORE16 prov-finish ok=0 type=%{public}ld missing=1", type);
        if (error) *error = [NSError errorWithDomain:@"AMSErrorDomain" code:307 userInfo:nil];
        return NO;
    }
    NSData *payload = [NSJSONSerialization dataWithJSONObject:@{@"settingInfo": siStr, @"transportKey": tkStr} options:0 error:nil];
    char path[128];
    if (type == 2L) snprintf(path, sizeof path, "/store/finish?session_id=%u", sessionID);
    else snprintf(path, sizeof path, "/md/finish?dsid=%llu&session_id=%u", (unsigned long long)dsid, sessionID);
    long st = 0;
    (void)loopback_http("POST", path, "application/json", payload, &st);
    os_log(OS_LOG_DEFAULT, "NABU STORE16 prov-finish ok=%{public}d type=%{public}ld status=%{public}ld", st == 200, type, st);
    if (st == 200) { if (error) *error = nil; return YES; }
    if (error) *error = [NSError errorWithDomain:@"AMSErrorDomain" code:307 userInfo:nil];
    return NO;
}

static pthread_mutex_t g_token_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t g_token_cv = PTHREAD_COND_INITIALIZER;
static char g_api_token[1536] = "";
static NSString *g_default_storefront = @"143465-19,29";

static void capture_api_token(NSData *data) {
    if (![data isKindOfClass:NSData.class] || data.length < 40 || data.length > 65536) return;
    NSString *str = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    const char *body = str.UTF8String;
    if (!body) return;
    char best[1536] = "";
    size_t best_len = 0;
    for (const char *p = body; *p != '\0'; p++) {
        if (*p == '"') {
            const char *end = strchr(p + 1, '"');
            if (!end) break;
            size_t len = (size_t)(end - p - 1);
            if (len > best_len && len < sizeof(best)) {
                best_len = len;
                memcpy(best, p + 1, len);
                best[len] = '\0';
            }
            p = end;
        }
    }
    if (best_len > 40) {
        pthread_mutex_lock(&g_token_mu);
        BOOL changed = (strcmp(g_api_token, best) != 0);
        if (changed) {
            strlcpy(g_api_token, best, sizeof(g_api_token));
            pthread_cond_broadcast(&g_token_cv);
        }
        pthread_mutex_unlock(&g_token_mu);
        if (changed) {
            NSData *td = [NSData dataWithBytes:best length:best_len];
            [td writeToFile:@"/private/var/tmp/nabu_api_token.txt" atomically:YES];
            os_log(OS_LOG_DEFAULT, "NABU STORE16 api-token captured=1 bytes=%{public}zu", best_len);
        }
    }
}

static id make_media_token(void) {
    Class tokCls = objc_getClass("AMSMediaToken");
    if (!tokCls) return nil;
    char buf[1536] = "";
    pthread_mutex_lock(&g_token_mu);
    if (g_api_token[0] == '\0') {
        NSString *disk = [NSString stringWithContentsOfFile:@"/private/var/nabu_auth/api_token.txt" encoding:NSUTF8StringEncoding error:nil];
        if (disk.length <= 40) {
            disk = [NSString stringWithContentsOfFile:@"/private/var/tmp/nabu_api_token.txt" encoding:NSUTF8StringEncoding error:nil];
        }
        disk = [disk stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
        if (disk.length > 40 && disk.length < sizeof(g_api_token)) {
            strlcpy(g_api_token, disk.UTF8String, sizeof(g_api_token));
        }
    }
    strlcpy(buf, g_api_token, sizeof(buf));
    pthread_mutex_unlock(&g_token_mu);
    if (buf[0] == '\0') return nil;
    NSString *tok = [NSString stringWithUTF8String:buf];
    NSDate *exp = [NSDate dateWithTimeIntervalSinceNow:86400.0];
    return ((id(*)(id, SEL, id, id, double, BOOL))objc_msgSend)(
        [tokCls alloc], sel_registerName("initWithString:expirationDate:lifetime:valid:"),
        tok, exp, 86400.0, YES);
}

static NSData *sapd_sign(NSData *data) {
    if (![data isKindOfClass:NSData.class] || data.length == 0 || data.length > 65536) return nil;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return nil;
    int yes = 1;
    setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof yes);
    struct timeval tv = {3, 0};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
    struct sockaddr_in addr = {
        .sin_len = sizeof addr,
        .sin_family = AF_INET,
        .sin_port = htons(8099),
        .sin_addr = {.s_addr = htonl(INADDR_LOOPBACK)}
    };
    if (connect(fd, (struct sockaddr *)&addr, sizeof addr) != 0) { close(fd); return nil; }
    NSMutableData *req = [NSMutableData data];
    NSString *hdr = [NSString stringWithFormat:
        @"POST /sign HTTP/1.1\r\nHost: 127.0.0.1:8099\r\nContent-Type: application/octet-stream\r\nContent-Length: %lu\r\nConnection: close\r\n\r\n",
        (unsigned long)data.length];
    [req appendData:[hdr dataUsingEncoding:NSUTF8StringEncoding]];
    [req appendData:data];
    const uint8_t *p = req.bytes;
    size_t rem = req.length;
    while (rem > 0) {
        ssize_t n = send(fd, p, rem, 0);
        if (n <= 0) { close(fd); return nil; }
        p += n; rem -= (size_t)n;
    }
    NSMutableData *resp = [NSMutableData data];
    uint8_t buf[8192];
    ssize_t n;
    while (resp.length < 65536 && (n = recv(fd, buf, sizeof buf, 0)) > 0) [resp appendBytes:buf length:(size_t)n];
    close(fd);
    if (resp.length < 12) return nil;
    const char *rb = (const char *)resp.bytes;
    const char *end = memmem(rb, resp.length, "\r\n\r\n", 4);
    int st = 0;
    sscanf(rb, "HTTP/%*s %d", &st);
    if (st != 200 || !end) return nil;
    size_t off = (size_t)((end + 4) - rb);
    if (off >= resp.length) return nil;
    NSData *sig = [NSData dataWithBytes:rb + off length:resp.length - off];
    os_log(OS_LOG_DEFAULT, "NABU STORE16 sapd-sign ok=1 bytes=%{public}lu", (unsigned long)sig.length);
    return sig;
}

static NSData *(*orig_mescal_sess_sign)(id, SEL, id, id, NSError *__autoreleasing *);
static NSData *hook_mescal_sess_sign(id self, SEL cmd, id data, id bag, NSError *__autoreleasing *err) {
    NSData *sig = sapd_sign(data);
    if (sig.length > 0) { if (err) *err = nil; return sig; }
    return orig_mescal_sess_sign ? orig_mescal_sess_sign(self, cmd, data, bag, err) : nil;
}

static NSString *(*orig_mescal_cls_sig)(id, SEL, id, long, id, NSError *__autoreleasing *);
static NSString *hook_mescal_cls_sig(id self, SEL cmd, id data, long type, id bag, NSError *__autoreleasing *err) {
    NSData *sig = sapd_sign(data);
    if (sig.length > 0) { if (err) *err = nil; return [sig base64EncodedStringWithOptions:0]; }
    return orig_mescal_cls_sig ? orig_mescal_cls_sig(self, cmd, data, type, bag, err) : nil;
}

static NSData *(*orig_mescal_fp_sign)(id, SEL, id, NSError *__autoreleasing *);
static NSData *hook_mescal_fp_sign(id self, SEL cmd, id data, NSError *__autoreleasing *err) {
    NSData *sig = sapd_sign(data);
    if (sig.length > 0) { if (err) *err = nil; return sig; }
    return orig_mescal_fp_sign ? orig_mescal_fp_sign(self, cmd, data, err) : nil;
}

static id (*orig_fetch_media_token)(id, SEL);
static id hook_fetch_media_token(id self, SEL cmd) {
    if (!orig_fetch_media_token) return nil;
    id real = orig_fetch_media_token(self, cmd);
    if (strcmp(getprogname(), "accountsd") == 0) return real;
    Class mutCls = objc_getClass("AMSMutablePromise");
    id ours = mutCls ? [[mutCls alloc] init] : nil;
    if (!ours || !real || ![real respondsToSelector:sel_registerName("addFinishBlock:")]) return real;
    void (^fb)(id, id) = ^(id result, id error) {
        if (((BOOL(*)(id, SEL))objc_msgSend)(ours, sel_registerName("isFinished"))) return;
        if (result) {
            ((void(*)(id, SEL, id))objc_msgSend)(ours, sel_registerName("finishWithResult:"), result);
            return;
        }
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), ^{
            id made = make_media_token();
            if (!made) {
                pthread_mutex_lock(&g_token_mu);
                if (g_api_token[0] == '\0') {
                    struct timespec rel = {6, 0};
                    pthread_cond_timedwait_relative_np(&g_token_cv, &g_token_mu, &rel);
                }
                pthread_mutex_unlock(&g_token_mu);
                made = make_media_token();
            }
            if (!((BOOL(*)(id, SEL))objc_msgSend)(ours, sel_registerName("isFinished"))) {
                if (made) {
                    os_log(OS_LOG_DEFAULT, "NABU STORE16 media-token fallback=1 proc=%{public}s", getprogname());
                    ((void(*)(id, SEL, id))objc_msgSend)(ours, sel_registerName("finishWithResult:"), made);
                } else if ([ours respondsToSelector:sel_registerName("finishWithError:")]) {
                    os_log(OS_LOG_DEFAULT, "NABU STORE16 media-token fallback=0 proc=%{public}s", getprogname());
                    NSError *fe = [error isKindOfClass:NSError.class] ? (NSError *)error
                        : [NSError errorWithDomain:@"AMSErrorDomain" code:301 userInfo:nil];
                    ((void(*)(id, SEL, id))objc_msgSend)(ours, sel_registerName("finishWithError:"), fe);
                }
            }
        });
    };
    ((void(*)(id, SEL, id))objc_msgSend)(real, sel_registerName("addFinishBlock:"), fb);
    return ours;
}

static id (*orig_sf_0)(id, SEL);
static id hook_sf_0(id self, SEL cmd) { id v = orig_sf_0 ? orig_sf_0(self, cmd) : nil; return v ?: g_default_storefront; }
static id (*orig_sf_1)(id, SEL, id);
static id hook_sf_1(id self, SEL cmd, id a) { id v = orig_sf_1 ? orig_sf_1(self, cmd, a) : nil; return v ?: g_default_storefront; }
static id (*orig_sf_2)(id, SEL);
static id hook_sf_2(id self, SEL cmd) { id v = orig_sf_2 ? orig_sf_2(self, cmd) : nil; return v ?: g_default_storefront; }

static void apply_req_flags(id req, NSURL *url) {
    if (!req) return;
    SEL sso = sel_registerName("set_preventsAppSSO:");
    if ([req respondsToSelector:sso]) ((void(*)(id, SEL, BOOL))objc_msgSend)(req, sso, YES);
    NSString *host = url.host;
    if (host && ([host containsString:@"amp-api"] || [host containsString:@"mzstatic.com"])) {
        SEL h3 = sel_registerName("setAssumesHTTP3Capable:");
        if ([req respondsToSelector:h3]) ((void(*)(id, SEL, BOOL))objc_msgSend)(req, h3, NO);
    }
}

typedef id (*mreq_init_fn)(__attribute__((ns_consumed)) id, SEL, NSURL *, NSURLRequestCachePolicy, NSTimeInterval) __attribute__((ns_returns_retained));
static mreq_init_fn orig_mreq_init;
__attribute__((ns_returns_retained))
static id hook_mreq_init(__attribute__((ns_consumed)) id self, SEL cmd, NSURL *url, NSURLRequestCachePolicy pol, NSTimeInterval to) {
    id r = orig_mreq_init ? orig_mreq_init(self, cmd, url, pol, to) : nil;
    apply_req_flags(r, url);
    return r;
}

static void (*orig_mreq_seturl)(id, SEL, NSURL *);
static void hook_mreq_seturl(id self, SEL cmd, NSURL *url) {
    if (orig_mreq_seturl) orig_mreq_seturl(self, cmd, url);
    apply_req_flags(self, url);
}

static BOOL hook_no_bool(id self, SEL cmd) { (void)self; (void)cmd; return NO; }
static BOOL hook_no_bool_arg(id self, SEL cmd, id arg) { (void)self; (void)cmd; (void)arg; return NO; }
static long hook_no_long(id self, SEL cmd) { (void)self; (void)cmd; return 0L; }

static NSURLRequest *rewrite_auth_native_if_needed(NSURLRequest *req, BOOL *is_auth_out) {
    if (is_auth_out) *is_auth_out = NO;
    if (!req || ![req isKindOfClass:NSURLRequest.class]) return req;
    NSURL *u = req.URL;
    if (!u || ![u.host isEqualToString:@"auth.itunes.apple.com"]) return req;
    if (is_auth_out) *is_auth_out = YES;
    if ([req.HTTPMethod isEqualToString:@"POST"] && [u.path isEqualToString:@"/auth/v1/native"]) {
        NSURLComponents *c = [NSURLComponents componentsWithURL:u resolvingAgainstBaseURL:NO];
        if (c) {
            c.path = @"/auth/v1/native/fast";
            NSURL *nu = c.URL;
            if (nu) {
                NSMutableURLRequest *m = [req mutableCopy];
                m.URL = nu;
                os_log(OS_LOG_DEFAULT, "NABU STORE16 auth-rewrite fast=1");
                return m;
            }
        }
    }
    return req;
}

static void log_auth_result(id result, NSError *err) {
    NSData *data = (result && [result respondsToSelector:sel_registerName("data")])
        ? ((id(*)(id, SEL))objc_msgSend)(result, sel_registerName("data")) : nil;
    NSURLResponse *resp = (result && [result respondsToSelector:sel_registerName("response")])
        ? ((id(*)(id, SEL))objc_msgSend)(result, sel_registerName("response")) : nil;
    long st = [resp isKindOfClass:NSHTTPURLResponse.class] ? (long)[(NSHTTPURLResponse *)resp statusCode] : 0L;
    NSString *ft = @"none";
    if ([data isKindOfClass:NSData.class] && data.length > 0 && data.length < 262144) {
        id obj = [NSPropertyListSerialization propertyListWithData:data options:NSPropertyListImmutable format:NULL error:NULL];
        if (!obj) obj = [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL];
        if ([obj isKindOfClass:NSDictionary.class]) {
            id v = obj[@"failureType"];
            if (v) ft = [[v description] substringToIndex:MIN([[v description] length], (NSUInteger)32)];
        }
    }
    os_log(OS_LOG_DEFAULT, "NABU STORE16 auth-resp status=%{public}ld bytes=%{public}lu err=%{public}ld failure=%{public}s",
           st, (unsigned long)([data isKindOfClass:NSData.class] ? data.length : 0UL), (long)err.code, ft.UTF8String ?: "none");
}

static void inspect_ams_promise(id promise, NSURL *url) {
    if (!promise || ![promise respondsToSelector:sel_registerName("addFinishBlock:")]) return;
    NSString *us = url.absoluteString;
    BOOL want_tok = (us && ([us containsString:@"apiToken"] || [us containsString:@"token"]));
    void (^fb)(id, id) = ^(id result, id error) {
        (void)error;
        if (want_tok && result && [result respondsToSelector:sel_registerName("data")]) {
            NSData *d = ((id(*)(id, SEL))objc_msgSend)(result, sel_registerName("data"));
            capture_api_token(d);
        }
    };
    ((void(*)(id, SEL, id))objc_msgSend)(promise, sel_registerName("addFinishBlock:"), fb);
}

static id (*orig_ams_dt_prom)(id, SEL, id);
static id hook_ams_dt_prom(id self, SEL cmd, id req) {
    id p = orig_ams_dt_prom ? orig_ams_dt_prom(self, cmd, req) : nil;
    if (strcmp(getprogname(), "accountsd") != 0 && [req respondsToSelector:@selector(URL)]) {
        NSURL *u = ((NSURL *(*)(id, SEL))objc_msgSend)(req, @selector(URL));
        inspect_ams_promise(p, u);
    }
    return p;
}

static id (*orig_ams_dt_pprom)(id, SEL, id);
static id hook_ams_dt_pprom(id self, SEL cmd, id reqProm) {
    id p = orig_ams_dt_pprom ? orig_ams_dt_pprom(self, cmd, reqProm) : nil;
    if (strcmp(getprogname(), "accountsd") != 0 && p && [p respondsToSelector:sel_registerName("addFinishBlock:")]) {
        void (^fb)(id, id) = ^(id result, id error) {
            (void)error;
            if (result && [result respondsToSelector:sel_registerName("response")] && [result respondsToSelector:sel_registerName("data")]) {
                NSURLResponse *resp = ((id(*)(id, SEL))objc_msgSend)(result, sel_registerName("response"));
                NSString *us = resp.URL.absoluteString;
                if (us && [us containsString:@"apiToken"]) {
                    NSData *d = ((id(*)(id, SEL))objc_msgSend)(result, sel_registerName("data"));
                    capture_api_token(d);
                }
            }
        };
        ((void(*)(id, SEL, id))objc_msgSend)(p, sel_registerName("addFinishBlock:"), fb);
    }
    return p;
}

static id (*orig_ams_dt_sp)(id, SEL, id, unsigned long long, void(^)(id, NSError *));
static id hook_ams_dt_sp(id self, SEL cmd, id req, unsigned long long sp, void(^comp)(id, NSError *)) {
    BOOL is_accountsd = (strcmp(getprogname(), "accountsd") == 0);
    BOOL is_auth = NO;
    NSURLRequest *eff = is_accountsd ? rewrite_auth_native_if_needed(req, &is_auth) : req;
    NSURL *u = [eff respondsToSelector:@selector(URL)] ? ((NSURL *(*)(id, SEL))objc_msgSend)(eff, @selector(URL)) : nil;
    BOOL want_tok = (!is_accountsd && u.absoluteString && [u.absoluteString containsString:@"apiToken"]);
    if ((is_auth || want_tok) && comp) {
        void (^cb)(id, NSError *) = [comp copy];
        return orig_ams_dt_sp ? orig_ams_dt_sp(self, cmd, eff, sp, ^(id r, NSError *e) {
            if (is_auth) log_auth_result(r, e);
            if (want_tok && r && [r respondsToSelector:sel_registerName("data")]) {
                NSData *d = ((id(*)(id, SEL))objc_msgSend)(r, sel_registerName("data"));
                capture_api_token(d);
            }
            cb(r, e);
        }) : nil;
    }
    return orig_ams_dt_sp ? orig_ams_dt_sp(self, cmd, eff, sp, comp) : nil;
}

static id (*orig_ams_dt)(id, SEL, id, void(^)(id, NSError *));
static id hook_ams_dt(id self, SEL cmd, id req, void(^comp)(id, NSError *)) {
    BOOL is_accountsd = (strcmp(getprogname(), "accountsd") == 0);
    BOOL is_auth = NO;
    NSURLRequest *eff = is_accountsd ? rewrite_auth_native_if_needed(req, &is_auth) : req;
    NSURL *u = [eff respondsToSelector:@selector(URL)] ? ((NSURL *(*)(id, SEL))objc_msgSend)(eff, @selector(URL)) : nil;
    BOOL want_tok = (!is_accountsd && u.absoluteString && [u.absoluteString containsString:@"apiToken"]);
    if ((is_auth || want_tok) && comp) {
        void (^cb)(id, NSError *) = [comp copy];
        return orig_ams_dt ? orig_ams_dt(self, cmd, eff, ^(id r, NSError *e) {
            if (is_auth) log_auth_result(r, e);
            if (want_tok && r && [r respondsToSelector:sel_registerName("data")]) {
                NSData *d = ((id(*)(id, SEL))objc_msgSend)(r, sel_registerName("data"));
                capture_api_token(d);
            }
            cb(r, e);
        }) : nil;
    }
    return orig_ams_dt ? orig_ams_dt(self, cmd, eff, comp) : nil;
}

static unsigned hook_method(const char *cls_name, const char *sel_name, BOOL is_class, IMP imp, IMP *orig_out) {
    Class cls = objc_getClass(cls_name);
    if (!cls) return 0;
    Method m = is_class ? class_getClassMethod(cls, sel_registerName(sel_name))
                        : class_getInstanceMethod(cls, sel_registerName(sel_name));
    if (!m) return 0;
    IMP prev = method_setImplementation(m, imp);
    if (orig_out) *orig_out = prev;
    return 1;
}

static atomic_bool g_ams_installed = false;
static void try_install_ams(void) {
    if (!objc_getClass("AMSAnisette")) return;
    if (atomic_exchange(&g_ams_installed, true)) return;
    unsigned n = 0;
    n += hook_method("AMSAnisette", "_headersForRequest:account:type:", YES, (IMP)hook_ams_ihdrs, (IMP *)&orig_ams_ihdrs);
    n += hook_method("AMSAnisette", "_handleActionName:actionData:account:type:bag:", YES, (IMP)hook_ams_action, (IMP *)&orig_ams_action);
    n += hook_method("AMSAnisette", "_eraseProvisioningForType:account:", YES, (IMP)hook_ams_erase, (IMP *)&orig_ams_erase);
    n += hook_method("AMSAnisette", "_syncMachineWithActionData:type:account:bag:", YES, (IMP)hook_ams_sync, (IMP *)&orig_ams_sync);
    n += hook_method("AMSAnisetteProvisionTask", "_startProvisioningWithOutputSessionID:error:", NO, (IMP)hook_prov_start, (IMP *)&orig_prov_start);
    n += hook_method("AMSAnisetteProvisionTask", "_processFinishProvisioningResult:sessionID:error:", NO, (IMP)hook_prov_finish, (IMP *)&orig_prov_finish);
    n += hook_method("AMSDefaults", "enableRemoteSecuritySigning", YES, (IMP)hook_no_bool, NULL);
    n += hook_method("AMSURLRequestEncoder", "enableRemoteSecuritySigning", NO, (IMP)hook_no_bool, NULL);
    n += hook_method("AMSDefaults", "reversePushEnabled", YES, (IMP)hook_no_long, NULL);
    n += hook_method("AMSURLProtocolHandler", "_shouldEnableReversePushForTask:", NO, (IMP)hook_no_bool_arg, NULL);
    n += hook_method("AMSURLSession", "dataTaskWithRequest:signpostID:completionHandler:", NO, (IMP)hook_ams_dt_sp, (IMP *)&orig_ams_dt_sp);
    n += hook_method("AMSURLSession", "dataTaskWithRequest:completionHandler:", NO, (IMP)hook_ams_dt, (IMP *)&orig_ams_dt);
    n += hook_method("AMSURLSession", "dataTaskPromiseWithRequest:", NO, (IMP)hook_ams_dt_prom, (IMP *)&orig_ams_dt_prom);
    n += hook_method("AMSURLSession", "dataTaskPromiseWithRequestPromise:", NO, (IMP)hook_ams_dt_pprom, (IMP *)&orig_ams_dt_pprom);
    n += hook_method("AMSMescalSession", "signData:bag:error:", NO, (IMP)hook_mescal_sess_sign, (IMP *)&orig_mescal_sess_sign);
    n += hook_method("AMSMescal", "signatureFromData:type:bag:error:", YES, (IMP)hook_mescal_cls_sig, (IMP *)&orig_mescal_cls_sig);
    n += hook_method("AMSMescalFairPlay", "signData:error:", NO, (IMP)hook_mescal_fp_sign, (IMP *)&orig_mescal_fp_sign);
    if (strcmp(getprogname(), "accountsd") != 0) {
        n += hook_method("AMSMediaTokenService", "fetchMediaToken", NO, (IMP)hook_fetch_media_token, (IMP *)&orig_fetch_media_token);
        n += hook_method("ACAccount", "ams_storefront", NO, (IMP)hook_sf_0, (IMP *)&orig_sf_0);
        n += hook_method("ACAccount", "ams_storefrontForMediaType:", NO, (IMP)hook_sf_1, (IMP *)&orig_sf_1);
        n += hook_method("AMSBagNetworkDataSource", "cachedStorefront", NO, (IMP)hook_sf_2, (IMP *)&orig_sf_2);
        n += hook_method("NSMutableURLRequest", "initWithURL:cachePolicy:timeoutInterval:", NO, (IMP)hook_mreq_init, (IMP *)&orig_mreq_init);
        n += hook_method("NSMutableURLRequest", "setURL:", NO, (IMP)hook_mreq_seturl, (IMP *)&orig_mreq_seturl);
    }
    os_log(OS_LOG_DEFAULT, "NABU STORE16 installed=%{public}u revision=8 proc=%{public}s", n, getprogname());
}

static void on_image_added(const struct mach_header *hdr, intptr_t slide) {
    (void)hdr; (void)slide;
    try_install_ams();
}

static int wants_store_hooks(const char *p) {
    return p && (!strcmp(p, "AppStore") || !strcmp(p, "appstored") || !strcmp(p, "amsaccountsd") ||
                 !strcmp(p, "amsengagementd") || !strcmp(p, "storekitd") || !strcmp(p, "itunesstored") ||
                 !strcmp(p, "accountsd"));
}

__attribute__((constructor)) static void initialize(void) {
    if (!wants_store_hooks(getprogname())) return;
    _dyld_register_func_for_add_image(on_image_added);
    try_install_ams();
}
